"""One Hermes identity with independently pinned conversation transports."""

from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import pytest
from conftest import FakeConnection, device
from support_app import client
from test_external_agents import PROMPT, admin, claim, events, headers, publish, turn_path
from test_turn_queue_socket import Frames

from orbit_hub.assistant.backend import ResumedSession
from orbit_hub.errors import HubError

# Bound each expected frame on the synthetic Mac WebSocket. Across 500 runs,
# the slowest group had p99 133 ms and max 173 ms. Two seconds gives over 11×
# the observed maximum on a shared runner. This does not bound a real turn.
MAC_FRAME_SECONDS = 2.0


@contextmanager
def mac_frames(http, auth):
    with http.websocket_connect("wss://localhost/v1/ws", headers=auth) as socket:
        yield Frames(socket)


def receive(mac, event, turn=None, *, mailbox=None):
    first = len(mac.seen)
    try:
        frame = mac.answer(turn, event, seconds=MAC_FRAME_SECONDS)
    except pytest.fail.Exception:
        observed = sorted({item["event"] for item in mac.seen if item.get("id") == turn})
        transport = ""
        if mailbox is not None:
            queued = any(entry["turn_id"] == turn for entry in events(*mailbox, wait=0)["events"])
            transport = (
                " Expected hermes-websocket. The agents-v1 mailbox contains this turn."
                if queued
                else " Expected hermes-websocket. The agents-v1 mailbox has no event for this turn."
            )
        pytest.fail(
            f"Expected {event} for {turn or 'the connection'} within {MAC_FRAME_SECONDS} s. "
            f"Mac WebSocket frames for it: {observed}.{transport}",
            pytrace=False,
        )
    unexpected = [
        item for item in mac.seen[first:] if item is not frame and item["event"] == "error"
    ]
    assert not unexpected, [(item.get("id"), item["data"].get("code")) for item in unexpected]
    assert frame["event"] == event, (
        f"Expected {event} for {turn or 'the connection'}. "
        f"The Mac received {frame['event']} ({frame['data'].get('code')})."
    )
    return frame["data"]


def send(mac, text=PROMPT, **params):
    turn = str(uuid4())
    mac.ws.send_json(
        {"v": 1, "id": turn, "method": "chat.send", "params": {"text": text, **params}}
    )
    return receive(mac, "chat.session", turn)["session_id"], turn


@pytest.fixture
def resumable_hermes(monkeypatch):
    async def resume(connection, stored_id):
        runtime_id = str(uuid4())
        connection.live_sessions.add(runtime_id)
        return ResumedSession(runtime_id, stored_id, None, False)

    monkeypatch.setattr(FakeConnection, "resume_session", resume)


@pytest.mark.parametrize("agent_id", ["default", "deimos"])
def test_cutover_and_rollback_preserve_conversations_and_roster(
    environment, capsys, agent_id, resumable_hermes
):
    settings, store, gateway = environment
    if agent_id != "default":
        settings = replace(
            settings,
            agents=({"id": agent_id, "name": "Deimos", "kind": "hermes", "profile": "deimos"},),
        )
    owner = headers(device(store, "Birch Workshop Mac")["token"])
    with (
        client((settings, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        before = receive(mac, "ready")
        old, first = send(mac, "Alder before cutover", agent_id=agent_id)
        receive(mac, "chat.completed", first)
    auth = headers(admin((settings,), capsys, "attach-external", agent_id))
    selected = replace(settings, hermes_agents_v1_agent=agent_id)
    with (
        client((selected, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        ready = receive(mac, "ready")
        assert ready["agents"] == before["agents"]
        assert ready["default_agent_id"] == before["default_agent_id"] == agent_id
        assert http.get("/v1/agents/me", headers=auth).json()["agent_id"] == agent_id
        new, second = send(mac, "Birch during cutover", agent_id=agent_id)
        old_again, legacy = send(mac, "Alder after cutover", agent_id=agent_id, session_id=old)
        assert old_again == old
        receive(mac, "chat.completed", legacy, mailbox=(http, auth))
        [event] = events(http, auth, wait=0)["events"]
        assert (event["conversation_id"], event["turn_id"]) == (new, second)
        target = turn_path(new, second)
        grant = claim(http, auth, target).json()["grant"]

    with (
        client((settings, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        receive(mac, "ready")
        rolled_back, third = send(mac, "Cedar after rollback", agent_id=agent_id)
        assert rolled_back not in {old, new}
        receive(mac, "chat.completed", third)
        for payload in [
            {"type": "message", "text": "Birch result after hub restart"},
            {"type": "turn.finished", "status": "completed"},
        ]:
            reply = publish(http, auth, target, grant, payload)
            assert reply.status_code == 200, reply.text
        assert receive(mac, "chat.completed", second)["text"] == "Birch result after hub restart"
        same, fourth = send(mac, "Birch after rollback", agent_id=agent_id, session_id=new)
        assert same == new
        [event] = events(http, auth, wait=0)["events"]
        assert (event["conversation_id"], event["turn_id"]) == (new, fourth)

    prompts = [
        params["text"]
        for connection in gateway.connections
        for method, params in connection.calls
        if method == "prompt.submit"
    ]
    assert [prompt.splitlines()[-1] for prompt in prompts] == [
        "Alder before cutover",
        "Alder after cutover",
        "Cedar after rollback",
    ]


def test_attached_installation_requires_a_configured_hermes_agent(environment, capsys):
    with pytest.raises(HubError) as caught:
        admin(environment, capsys, "attach-external", "absent")
    assert caught.value.code == "hermes_agent_not_configured"


def test_selected_transport_requires_owner_registration(environment):
    settings, store, gateway = environment
    selected = replace(settings, hermes_agents_v1_agent="default")
    owner = headers(device(store)["token"])
    with (
        client((selected, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        turn = str(uuid4())
        mac.ws.send_json(
            {"v": 1, "id": turn, "method": "chat.send", "params": {"text": "Birch check"}}
        )
        error = receive(mac, "error", turn)
        assert error["code"] == "external_installation_missing"
        assert error["refusal"]["transport"] == "agents-v1"
        assert error["refusal"]["observed_at_ms"] == 1_001_000
        assert http.get("/v1/sessions", headers=owner).json()["sessions"] == []
    assert gateway.connections == []


def test_unreachable_websocket_keeps_its_conversation_out_of_the_plugin_mailbox(
    environment, capsys, monkeypatch
):
    settings, store, gateway = environment
    owner = headers(device(store)["token"])
    with (
        client(environment) as http,
        mac_frames(http, owner) as mac,
    ):
        old, turn = send(mac, agent_id="default")
        receive(mac, "chat.completed", turn)
    auth = headers(admin(environment, capsys, "attach-external", "default"))
    selected = replace(settings, hermes_agents_v1_agent="default")

    async def unavailable(_self):
        raise HubError("upstream_unavailable", "The fixture Hermes WebSocket is unreachable")

    monkeypatch.setattr(FakeConnection, "open", unavailable)
    with (
        client((selected, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        turn = str(uuid4())
        mac.ws.send_json(
            {
                "v": 1,
                "id": turn,
                "method": "chat.send",
                "params": {"session_id": old, "text": "Alder remains pinned"},
            }
        )
        error = receive(mac, "error", turn, mailbox=(http, auth))
        assert error["code"] == "upstream_unavailable"
        assert error["refusal"]["transport"] == "hermes-websocket"
        assert error["refusal"]["observed_at_ms"] == 1_001_000
        fresh, sent = send(mac, agent_id="default")
        [event] = events(http, auth, wait=0)["events"]
        assert (event["conversation_id"], event["turn_id"]) == (fresh, sent)


def test_revoked_transport_refuses_with_timestamp_without_falling_back(environment, capsys):
    settings, store, gateway = environment
    auth = headers(admin(environment, capsys, "attach-external", "default"))
    owner = headers(device(store)["token"])
    selected = replace(settings, hermes_agents_v1_agent="default")
    with (
        client((selected, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        session, turn = send(mac, agent_id="default")
        target = turn_path(session, turn)
        grant = claim(http, auth, target).json()["grant"]
        assert (
            publish(
                http, auth, target, grant, {"type": "turn.finished", "status": "completed"}
            ).status_code
            == 200
        )
        receive(mac, "chat.completed", turn)

    store.external_agents.change_credential("default", rotate=False, now_ms=1_000_123)
    with (
        client((settings, store, gateway)) as http,
        mac_frames(http, owner) as mac,
    ):
        refused = str(uuid4())
        mac.ws.send_json(
            {
                "v": 1,
                "id": refused,
                "method": "chat.send",
                "params": {"session_id": session, "text": "Do not switch transports"},
            }
        )
        error = receive(mac, "error", refused)
        assert error["code"] == "external_agent_revoked"
        assert error["refusal"]["transport"] == "agents-v1"
        assert error["refusal"]["since_ms"] == 1_000_123
        history = http.get(f"/v1/sessions/{session}/messages", headers=owner).json()
        assert len(history["messages"]) == 1
    assert gateway.connections == []
