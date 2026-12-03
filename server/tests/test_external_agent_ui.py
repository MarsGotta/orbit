"""Refusals and restart recovery for surfaces and native cards."""

from uuid import uuid4

import pytest
from conftest import device
from support_app import client
from test_external_agents import (
    admin,
    claim,
    events,
    headers,
    publish,
    receive,
    refused,
    send,
    turn_path,
)

from orbit_hub.storage import Store

SPEC = {"version": 1, "root": {"component": "ki-badge", "slots": {"": ["Birch Workshop"]}}}
SURFACE = {"type": "ui.publish", "spec": SPEC, "fallback": "Birch Workshop"}
APPROVAL = {"type": "approval.request", "description": "Reserve a seat for Ada Vale?"}
MAC = "wss://localhost/v1/ws"


@pytest.fixture
def parties(environment, capsys):
    owner = device(environment[1], "Birch Workshop Mac")
    credentials = {
        agent_id: headers(
            admin(
                environment,
                capsys,
                "add-external",
                "--id",
                agent_id,
                "--name",
                name,
                "--permission",
                "events:read",
                "--permission",
                "messages:write",
                *permissions,
            )
        )
        for agent_id, name, permissions in (
            (
                "birch",
                "Birch",
                ("--permission", "ui:write", "--permission", "interactions:request"),
            ),
            ("cedar", "Cedar", ()),
        )
    }
    return credentials, headers(owner["token"])


def result(response):
    assert response.status_code == 200, response.text
    return response.json()


def command(mac, method, **params):
    op = str(uuid4())
    mac.send_json({"v": 1, "id": op, "method": method, "params": params})
    return op


def begin(http, mac, auth):
    session, turn = send(mac)
    target = turn_path(session, turn)
    grant = result(claim(http, auth, target))["grant"]
    return session, turn, target, grant


def test_surface_uses_the_group_schema_and_one_surface_limit(environment, parties):
    agents, mac_auth = parties
    auth = agents["birch"]
    with client(environment) as http, http.websocket_connect(MAC, headers=dict(mac_auth)) as mac:
        _, _, target, grant = begin(http, mac, auth)
        refused(publish(http, agents["cedar"], target, grant, SURFACE), 403, "permission_missing")
        groups = dict.fromkeys(("screen", "control", "calendar", "meetings", "files"), False)
        result(
            http.put(
                "/v1/agents/birch/access",
                headers=mac_auth,
                json={"groups": {**groups, "generated_ui": False}},
            )
        )
        disabled = refused(
            publish(http, auth, target, grant, SURFACE), 403, "agent_access_disabled"
        )
        assert disabled["group"] == "generated_ui"
        result(
            http.put(
                "/v1/agents/birch/access",
                headers=mac_auth,
                json={"groups": {**groups, "generated_ui": True}},
            )
        )
        oversized = refused(
            publish(http, auth, target, grant, {**SURFACE, "fallback": "a" * 16_384}),
            422,
            "ui_bytes",
        )
        assert oversized["bytes"] > oversized["max_bytes"] == 16_384
        result(publish(http, auth, target, grant, SURFACE))
        refusal = refused(
            publish(http, auth, target, grant, {**SURFACE, "fallback": "Different"}),
            409,
            "ui_surfaces",
        )
        assert (refusal["surfaces"], refusal["max_surfaces"]) == (2, 1)


def test_card_recovers_after_restart_and_only_the_device_can_decide(environment, parties):
    agents, mac_auth = parties
    auth = agents["birch"]
    with client(environment) as http, http.websocket_connect(MAC, headers=dict(mac_auth)) as mac:
        session, turn, target, grant = begin(http, mac, auth)
        request_id = result(publish(http, auth, target, grant, APPROVAL))["request_id"]
        output = {"type": "interaction.receipt", "request_id": request_id, "applied": True}
        refused(publish(http, auth, target, grant, output), 409, "interaction_decision_missing")
        refused(
            publish(http, auth, target, grant, {"type": "approval.responded", "choice": "once"}),
            422,
            "invalid_agent_body",
        )
        assert events(http, auth)["events"] == []
    settings, _, adapter = environment
    fresh = Store(settings.data_dir, settings.key_file)
    try:
        with (
            client((settings, fresh, adapter)) as http,
            http.websocket_connect(MAC, headers=dict(mac_auth)) as mac,
        ):
            observed = command(mac, "chat.observe", session_id=session)
            [pending] = receive(mac, "state.snapshot", observed)["sessions"][0]["pending"]
            assert pending["request_id"] == request_id
            answer = command(
                mac,
                "approval.respond",
                session_id=session,
                turn_id=turn,
                request_id=request_id,
                approved=False,
            )
            [event] = events(http, auth, wait=5)["events"]
            assert event["type"] == "approval.responded"
            assert event["data"] == {"request_id": request_id, "choice": "deny"}
            key = str(uuid4())
            receipt = result(publish(http, auth, target, grant, output, key))
            assert result(publish(http, auth, target, grant, output, key)) == receipt
            refused(
                publish(http, auth, target, grant, {**output, "applied": False}, key),
                409,
                "idempotency_collision",
            )
            resolved = receive(mac, "interaction.resolved", answer)
            assert resolved["applied"] is True and resolved["resolved"] == 1
            assert events(http, auth)["events"] == []
    finally:
        fresh.close()


def test_stop_can_interrupt_a_decision_waiting_for_its_receipt(environment, parties):
    agents, mac_auth = parties
    auth = agents["birch"]
    with client(environment) as http, http.websocket_connect(MAC, headers=dict(mac_auth)) as mac:
        session, turn, target, grant = begin(http, mac, auth)
        request_id = result(publish(http, auth, target, grant, APPROVAL))["request_id"]
        decision = command(
            mac,
            "approval.respond",
            session_id=session,
            turn_id=turn,
            request_id=request_id,
            approved=True,
        )
        [event] = events(http, auth, wait=5)["events"]
        assert event["type"] == "approval.responded"
        stop = command(mac, "chat.interrupt", session_id=session, turn_id=turn)
        replies = {}
        while replies.keys() != {decision, stop}:
            frame = mac.receive_json()
            if frame["id"] in {decision, stop}:
                replies[frame["id"]] = frame
        assert replies[stop]["event"] == "chat.interrupted"
        assert replies[decision]["data"]["code"] == "outcome_unknown"
        assert [event["type"] for event in events(http, auth)["events"]] == [
            "turn.cancel_requested"
        ]
        refused(
            publish(
                http,
                auth,
                target,
                grant,
                {
                    "type": "interaction.receipt",
                    "request_id": request_id,
                    "applied": True,
                },
            ),
            409,
            "turn_cancelled",
        )


def test_receipt_updates_only_the_card_that_received_a_decision(environment, parties):
    agents, mac_auth = parties
    auth = agents["birch"]
    with client(environment) as http, http.websocket_connect(MAC, headers=dict(mac_auth)) as mac:
        session, turn, target, grant = begin(http, mac, auth)
        approval = result(publish(http, auth, target, grant, APPROVAL))["request_id"]
        clarification = result(
            publish(
                http,
                auth,
                target,
                grant,
                {
                    "type": "clarification.request",
                    "question": "Which bay?",
                },
            )
        )["request_id"]
        decision = command(
            mac,
            "approval.respond",
            session_id=session,
            turn_id=turn,
            request_id=approval,
            approved=True,
        )
        [received] = events(http, auth, wait=5)["events"]
        assert received["data"] == {"request_id": approval, "choice": "once"}
        result(
            publish(
                http,
                auth,
                target,
                grant,
                {
                    "type": "interaction.receipt",
                    "request_id": approval,
                    "applied": False,
                },
            )
        )
        assert receive(mac, "interaction.expired", decision)["applied"] is False
        observed = command(mac, "chat.observe", session_id=session)
        [pending] = receive(mac, "state.snapshot", observed)["sessions"][0]["pending"]
        assert (pending["request_id"], pending["question"]) == (clarification, "Which bay?")
