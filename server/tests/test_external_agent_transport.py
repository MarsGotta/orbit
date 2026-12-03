"""Interruption, privacy and measurements at the public Mac and agent boundaries."""

import asyncio
import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from uuid import uuid4

import httpx
import pytest
from conftest import device
from support_app import client
from test_error_reports import FakeSentry, LogLines
from test_external_agents import (
    PROMPT,
    admin,
    claim,
    events,
    external,
    headers,
    publish,
    receive,
    refused,
    send,
    turn_path,
)

__all__ = ["external"]


@pytest.mark.parametrize("operation", ["claim", "outputs"])
async def test_revoke_after_authentication_while_the_request_body_is_open(
    environment, external, capsys, operation
):
    agent, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        target = turn_path(*send(mac))
        output = {}
        if operation == "outputs":
            grant = claim(http, agent, target).json()["grant"]
            output = {"type": "message", "grant": grant, "text": "Would have been written"}
        body = json.dumps(output).encode()
        entered, revoked = asyncio.Event(), asyncio.Event()

        async def chunks():
            entered.set()
            yield body[:1]
            await revoked.wait()
            yield body[1:]

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=http.app), base_url="https://localhost"
        ) as connecting:
            pending = asyncio.create_task(
                connecting.post(
                    target + "/" + operation,
                    headers={**agent, "Idempotency-Key": str(uuid4())},
                    content=chunks(),
                )
            )
            try:
                await asyncio.wait_for(entered.wait(), 5)
                await asyncio.to_thread(admin, environment, capsys, "revoke", "birch")
            finally:
                revoked.set()
            refused(await asyncio.wait_for(pending, 5), 401, "credential_revoked")
        conversation = target.split("/")[-3]
        rows = http.get(f"/v1/sessions/{conversation}/messages", headers=mac_auth).json()[
            "messages"
        ]
        assert [row["text"] for row in rows] == [PROMPT]


class LoseResponse(httpx.BaseTransport):
    """Cut at the transport before sending or after the real hub commits."""

    def __init__(self, transport, after):
        self.transport, self.after = transport, after

    def handle_request(self, request):
        if self.after:
            response = self.transport.handle_request(request)
            try:
                assert response.status_code == 200
            finally:
                response.close()
        raise httpx.ReadError("Synthetic connection loss")


def test_lost_claim_and_publish_responses_preserve_the_only_attempt(environment, external):
    agent, mac_auth = external
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        first, second = send(mac), send(mac, "Another Birch enquiry")
        p1, p2 = turn_path(*first), turn_path(*second)
        claim_key, write_key = str(uuid4()), str(uuid4())
        for after in (False, True):
            with (
                httpx.Client(
                    transport=LoseResponse(http._transport, after),
                    base_url="https://localhost",
                ) as cut,
                pytest.raises(httpx.ReadError),
            ):
                claim(cut, agent, p1, claim_key)
            expected = [second[1]] if after else [first[1], second[1]]
            assert [event["turn_id"] for event in events(http, agent)["events"]] == expected
        grant = claim(http, agent, p1, claim_key).json()["grant"]
        other_grant = claim(http, agent, p2).json()["grant"]
        answer = {"type": "message", "text": "One Birch answer"}
        refused(publish(http, agent, p2, grant, answer, write_key), 409, "attempt_substituted")
        for after in (False, True):
            with (
                httpx.Client(
                    transport=LoseResponse(http._transport, after),
                    base_url="https://localhost",
                ) as cut,
                pytest.raises(httpx.ReadError),
            ):
                publish(cut, agent, p1, grant, answer, write_key)
            path = f"/v1/sessions/{first[0]}/messages"
            rows = http.get(path, headers=mac_auth).json()["messages"]
            assert [row["text"] for row in rows] == (
                [PROMPT, answer["text"]] if after else [PROMPT]
            )
        receipt = publish(http, agent, p1, grant, answer, write_key)
        assert receipt.status_code == 200
        assert publish(http, agent, p2, other_grant, answer, write_key).status_code == 200
        assert publish(http, agent, p1, grant, answer, write_key).json() == receipt.json()
        rows = http.get(f"/v1/sessions/{first[0]}/messages", headers=mac_auth).json()["messages"]
        assert sum(row["role"] == "assistant" for row in rows) == 1


@pytest.mark.parametrize("attached", [False, True], ids=["standalone", "deimos"])
def test_agent_markers_are_absent_from_sqlite_logs_and_sentry(
    environment, capsys, monkeypatch, attached
):
    settings, store, backend = environment
    if attached:
        agent_id = "default"
        secret = admin(environment, capsys, "attach-external", agent_id)
        settings = replace(settings, hermes_agents_v1_agent=agent_id)
    else:
        agent_id = "birch"
        secret = admin(environment, capsys, "add-external", "--id", agent_id, "--name", "Birch")
        assert len(secret.splitlines()) == 1
    agent = headers(secret)
    mac_auth = headers(device(store, "Ada’s Mac")["token"])
    prompt = "SYNTHETIC_PROMPT_AGENTS_837c"
    final = "SYNTHETIC_TEXT_AGENTS_ab32"
    body_marker = "SYNTHETIC_BODY_AGENTS_f2a9"
    with FakeSentry() as sentry, LogLines() as logged:
        reported = replace(settings, error_reports={"dsn": sentry.dsn})
        with (
            client((reported, store, backend)) as http,
            http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
        ):
            target = turn_path(*send(mac, prompt, agent_id=agent_id))
            event = events(http, agent)["events"][0]
            assert event["data"]["text"] == prompt
            grant = claim(http, agent, target).json()["grant"]
            receipt = publish(http, agent, target, grant, {"type": "message", "text": final})
            assert receipt.status_code == 200
            with store.reading() as db:
                [digest] = db.execute("SELECT digest FROM external_credentials").fetchone()
                assert digest == hashlib.sha256(secret.encode()).hexdigest()
                [sealed] = db.execute("SELECT body FROM external_events").fetchone()
                assert prompt.encode() not in sealed

            def broken(_digest, _conversation, _turn, _key, output, _now_ms):
                raise RuntimeError(f"Synthetic exception {prompt} {output.text} {secret}")

            monkeypatch.setattr(store.external_agents, "publish", broken)
            refused(
                publish(http, agent, target, grant, {"type": "message", "text": body_marker}),
                500,
                "internal_error",
            )
    logs = json.dumps(logged.lines)
    envelopes = b"".join(sentry.bodies)
    assert logged.with_event("internal_error")
    assert any(item["tags"]["route"].endswith("/outputs") for _, item in sentry.items())
    for marker in (prompt, final, body_marker, grant, secret, agent["Authorization"]):
        assert marker not in logs
        assert marker.encode() not in envelopes


def test_external_latency_sample(environment, external, monkeypatch):
    agent, mac_auth = external
    repository = environment[1].external_agents
    page, notify = repository.event_page, repository.notify
    parked = Event()
    admitted_at = []

    def mark_poll(*args):
        result = page(*args)
        if not result[1]:
            parked.set()
        return result

    def mark_admission():
        admitted_at.append(time.perf_counter_ns())
        notify()

    monkeypatch.setattr(repository, "event_page", mark_poll)
    monkeypatch.setattr(repository, "notify", mark_admission)

    def poll_and_mark(http, cursor):
        result = events(http, agent, after=cursor, wait=10)
        return result, time.perf_counter_ns()

    def first_text_and_mark(mac, turn):
        result = receive(mac, "chat.delta", turn)
        return result, time.perf_counter_ns()

    to_delivery, to_first = [], []
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
        ThreadPoolExecutor(max_workers=2) as threads,
    ):
        cursor = events(http, agent)["cursor"]
        for number in range(100):
            parked.clear()
            poll = threads.submit(poll_and_mark, http, cursor)
            assert parked.wait(5)
            conversation, turn = send(mac, f"Birch timing sample {number}")
            page_result, delivered_at = poll.result(timeout=5)
            [event] = page_result["events"]
            assert (event["conversation_id"], event["turn_id"]) == (conversation, turn)
            cursor = page_result["cursor"]
            delta = threads.submit(first_text_and_mark, mac, turn)
            target = turn_path(conversation, turn)
            grant = claim(http, agent, target).json()["grant"]
            assert (
                publish(
                    http,
                    agent,
                    target,
                    grant,
                    {
                        "type": "text.progress",
                        "seq": 1,
                        "text": "Birch timing reply",
                    },
                ).status_code
                == 200
            )
            text, first_at = delta.result(timeout=5)
            assert text["text"] == "Birch timing reply"
            assert (
                publish(
                    http, agent, target, grant, {"type": "turn.finished", "status": "completed"}
                ).status_code
                == 200
            )
            to_delivery.append(delivered_at - admitted_at[-1])
            to_first.append(first_at - delivered_at)
    assert len(to_delivery) == len(to_first) == 100
    for name, samples in (
        ("admission_to_delivery", to_delivery),
        ("delivery_to_first_text", to_first),
    ):
        ordered = sorted(samples)
        assert ordered[0] >= 0
        figures = {
            f"p{p}": round(ordered[math.ceil(p * len(ordered) / 100) - 1] / 1e6, 3)
            for p in (50, 95, 99)
        }
        print(
            name,
            json.dumps(
                {**figures, "max": round(ordered[-1] / 1e6, 3), "n": len(ordered), "unit": "ms"}
            ),
        )
