"""A Mac answers stored interfaces through the public WebSocket."""

import json
from contextlib import contextmanager
from uuid import uuid4

import pytest
from conftest import device
from test_generated_ui import HEADER
from test_generated_ui import ui_hub as generated_ui_hub
from test_openai_assistant import next_event, turn_frames

ui_hub = generated_ui_hub

SPEC = {
    "version": 1,
    "actions": ["confirm", "unused"],
    "root": {
        "component": "ki-card",
        "slots": {
            "": [
                {"component": "ki-input", "id": "bay", "props": {"label": "Bay"}},
                {
                    "component": "ki-button",
                    "action": "confirm",
                    "collect": {"bay": "bay"},
                    "slots": {"": ["Confirm"]},
                },
                {
                    "component": "ki-button",
                    "id": "confirm-empty",
                    "action": {"click": "confirm"},
                },
            ]
        },
    },
}


def prepare(hub, agent="lyra", original=None):
    http, store, _, pair = hub
    headers = {"Authorization": f"Bearer {pair['token']}", **HEADER}
    if original is None:
        session = store.chat.create_session(pair["device_id"], agent, "live", "stored", "old", 1000)
        user = store.chat.append_message(session, "user", "Show the freight bay.", now_ms=1000)
    else:
        session, user = original
    surface = {
        "id": str(uuid4()),
        "catalog_version": "1.12.0",
        "spec": SPEC,
        "revision": 1,
        "fallback": "Choose a freight bay.",
    }
    message_id, _, _ = store.chat.emit_ui(session, user, surface, 1001)
    return (
        http,
        headers,
        {
            "session_id": session,
            "message_id": str(message_id),
            "surface_id": surface["id"],
            "revision": 1,
            "action": "confirm",
            "path": "root.slots.[1]",
            "values": {"bay": "Four"},
        },
    )


@contextmanager
def live_surface(hub, agent="lyra"):
    http, store, _, pair = hub
    headers = {"Authorization": f"Bearer {pair['token']}", **HEADER}
    with http.websocket_connect("wss://localhost/v1/ws", headers=headers) as ws:
        ws.receive_json()
        turn = str(uuid4())
        ws.send_json(
            {
                "v": 1,
                "id": turn,
                "method": "chat.send",
                "params": {"text": "Show the freight bay.", "agent_id": agent},
            }
        )
        complete = turn_frames(ws, turn)[-1]
        assert complete["event"] == "chat.completed", complete
        session = complete["data"]["session_id"]
        [user, _] = store.chat.session_messages(pair["device_id"], session, None, 2)["messages"]
        _, _, params = prepare(hub, agent, (session, user["id"]))
        yield http, headers, ws, params


def action(ws, params, submission=None):
    submission = submission or str(uuid4())
    ws.send_json({"v": 1, "id": submission, "method": "chat.ui.action", "params": params})
    return submission


def receipt(ws, submission):
    while True:
        frame = next_event(ws)
        if frame["event"] == "error" or (
            frame["id"] == submission and frame["event"] == "chat.ui.action.accepted"
        ):
            return frame


@pytest.mark.parametrize("agent", ["lyra", "claude-code", "codex", "atlas"])
def test_action_reaches_the_conversations_agent_once(ui_hub, agent):
    _, store, adapter, _ = ui_hub
    with live_surface(ui_hub, agent) as (http, headers, ws, params):
        session = params["session_id"]
        path = f"/v1/sessions/{session}/messages"
        submission = action(ws, params)
        action(ws, params, submission)
        accepted, completed = [], False
        while len(accepted) < 2 or not completed:
            frame = next_event(ws)
            assert frame["event"] != "error", frame
            if frame["id"] == submission:
                if frame["event"] == "chat.ui.action.accepted":
                    accepted.append(frame)
                elif frame["event"] == "chat.completed":
                    completed = True
        first, replay = accepted
        assert first == replay
        action(ws, params, submission)
        assert first == receipt(ws, submission)
        action(ws, {**params, "values": {"bay": "Five"}}, submission)
        assert receipt(ws, submission)["data"]["code"] == "operation_conflict"
    sent = [
        json.dumps(data, ensure_ascii=False)
        for connection in adapter.connections
        for method, data in connection.calls
        if method == "prompt.submit" and "UI action" in str(data)
    ]
    assert len(sent) == 1
    assert 'UI action \\"confirm\\" on surface ' in sent[0] and "Four" in sent[0]
    rows = http.get(path, headers=headers).json()["messages"]
    [row] = [row for row in rows if row.get("client_id") == submission]
    assert row["ui_action"] == {
        key: params[key]
        for key in ("message_id", "surface_id", "revision", "action", "path", "values")
    }
    assert row["role"] == "user"
    with store.reading() as db:
        body, structured = db.execute(
            "SELECT body, ui_action FROM messages WHERE client_id=?", (submission,)
        ).fetchone()
    assert b"Four" not in body and b"Four" not in structured


@pytest.mark.parametrize(
    ("changed", "code", "facts"),
    [
        ({"revision": 0}, "ui_action_revision", {"revision": 0, "current_revision": 1}),
        ({"action": "unknown"}, "ui_action_undeclared", {}),
        ({"action": "unused"}, "ui_action_unbound", {}),
        ({"path": "root"}, "ui_action_unbound", {}),
        ({"values": {}}, "ui_action_fields", {"missing": 1, "extra": 0}),
        (
            {"values": {"bay": "Four", "extra": True}},
            "ui_action_fields",
            {"missing": 0, "extra": 1},
        ),
        ({"values": {"bay": ["Four"]}}, "ui_action_value_type", {"invalid": 1}),
        ({"message_id": "1"}, "ui_action_surface", {}),
    ],
)
def test_refusals_do_not_store_a_message_or_reserve_its_uuid(ui_hub, changed, code, facts):
    http, headers, params = prepare(ui_hub)
    _, store, adapter, pair = ui_hub
    with http.websocket_connect("wss://localhost/v1/ws", headers=headers) as ws:
        ws.receive_json()
        submission = action(ws, {**params, **changed})
        error = receipt(ws, submission)
    assert error["id"] == submission
    assert error["data"]["code"] == code, error
    assert facts.items() <= error["data"]["refusal"].items()
    assert store.operations.get(pair["device_id"], submission) is None
    assert not adapter.connections
    assert (
        http.get(f"/v1/sessions/{params['session_id']}/messages", headers=headers).json()["total"]
        == 2
    )


def test_budget_uses_compact_utf8_and_accepts_its_edge(ui_hub):
    with live_surface(ui_hub) as (_http, _headers, ws, params):
        params["values"]["bay"] = ""
        empty_bytes = len(json.dumps(params, ensure_ascii=False, separators=(",", ":")).encode())
        field_bytes = 4096 - empty_bytes
        params["values"]["bay"] = "é" * (field_bytes // 2) + "a" * (field_bytes % 2 + 1)
        rejected = receipt(ws, action(ws, params))
        assert rejected["data"]["code"] == "ui_action_bytes", rejected
        assert rejected["data"]["refusal"]["bytes"] == 4097
        assert rejected["data"]["refusal"]["max_bytes"] == 4096
        params["values"]["bay"] = params["values"]["bay"][:-1]
        assert receipt(ws, action(ws, params))["event"] == "chat.ui.action.accepted"


def test_action_requires_the_owners_socket_and_its_opt_in(ui_hub):
    http, headers, params = prepare(ui_hub)
    other = device(ui_hub[1])
    for sent, code in (
        ({"Authorization": headers["Authorization"]}, "ui_action_opt_in"),
        ({**HEADER, "Authorization": f"Bearer {other['token']}"}, "session_not_found"),
    ):
        with http.websocket_connect("wss://localhost/v1/ws", headers=sent) as ws:
            ws.receive_json()
            refused = receipt(ws, action(ws, params))
            assert refused["data"]["code"] == code, refused


def test_action_shares_the_fifo_and_its_ceiling_with_chat_send(ui_hub, monkeypatch):
    from conftest import FakeConnection

    from orbit_hub.assistant.backend import MessageComplete

    original = FakeConnection.rpc

    async def hold(self, method, data):
        if method == "prompt.submit" and "Hold the bay." in str(data):
            self.calls.append((method, data))
            return {"status": "streaming"}
        return await original(self, method, data)

    monkeypatch.setattr(FakeConnection, "rpc", hold)
    with live_surface(ui_hub) as (http, _headers, ws, params):
        session = params["session_id"]

        def chat(text):
            turn = str(uuid4())
            ws.send_json(
                {
                    "v": 1,
                    "id": turn,
                    "method": "chat.send",
                    "params": {"session_id": session, "text": text},
                }
            )
            return turn

        held = chat("Hold the bay.")
        while True:
            frame = next_event(ws)
            assert frame["event"] != "error", frame
            if frame["id"] == held and frame["data"].get("status") == "streaming":
                break
        chat("First in line.")
        queued = action(ws, params)
        action(ws, params, queued)
        chat("Third in line.")
        fourth = chat("Fourth in line.")
        overflow = action(ws, params)
        error = receipt(ws, overflow)
        assert error["id"] == overflow and error["data"]["code"] == "too_many_waiting_turns"
        assert error["data"]["refusal"]["count"] == 5
        assert error["data"]["refusal"]["max"] == 4
        connection = ui_hub[2].connections[-1]
        http.portal.call(
            connection.on_event,
            MessageComplete(next(iter(connection.live_sessions)), "", "completed"),
        )
        accepted = receipt(ws, queued)
        assert accepted["event"] == "chat.ui.action.accepted", accepted
        assert receipt(ws, queued) == accepted
        assert turn_frames(ws, fourth)[-1]["event"] == "chat.completed"
    prompts = [str(data) for method, data in connection.calls if method == "prompt.submit"]
    assert "First in line." in prompts[2]
    assert 'UI action "confirm"' in prompts[3]


def test_a_surface_cannot_be_submitted_from_another_assistant_message(ui_hub):
    _, store, _, pair = ui_hub
    http, headers, first = prepare(ui_hub)
    session = first["session_id"]
    other_user = store.chat.append_message(session, "user", "Show the next bay.", now_ms=1002)
    _, _, second = prepare(ui_hub, original=(session, other_user))
    assert first["surface_id"] != second["surface_id"]
    with http.websocket_connect("wss://localhost/v1/ws", headers=headers) as ws:
        ws.receive_json()
        sent = action(ws, {**first, "message_id": second["message_id"]})
        assert receipt(ws, sent)["data"]["code"] == "ui_action_surface"
    assert store.operations.get(pair["device_id"], sent) is None


def test_the_saved_action_recovers_its_receipt_if_the_ledger_write_is_lost(ui_hub, monkeypatch):
    _, store, adapter, pair = ui_hub
    with live_surface(ui_hub) as (http, headers, ws, params):
        submission = str(uuid4())
        finish = store.operations.finish

        def write(device_id, request_id, response):
            if request_id == submission:
                raise OSError("invented interruption of the receipt write")
            finish(device_id, request_id, response)

        monkeypatch.setattr(store.operations, "finish", write)
        action(ws, params, submission)
        first = receipt(ws, submission)
        assert first["event"] == "chat.ui.action.accepted", first
        assert turn_frames(ws, submission)[-1]["event"] == "chat.completed"
    assert store.operations.get(pair["device_id"], submission)["response"] is None
    with http.websocket_connect("wss://localhost/v1/ws", headers=headers) as ws:
        ws.receive_json()
        action(ws, params, submission)
        assert receipt(ws, submission) == first
    assert (
        sum(
            method == "prompt.submit" and "UI action" in str(data)
            for connection in adapter.connections
            for method, data in connection.calls
        )
        == 1
    )
