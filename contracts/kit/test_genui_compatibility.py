"""An API agent emits through the packaged translator to two device clients."""

import json
import time
from uuid import uuid4

from kit_hub import (
    AGENT_ID,
    GENUI_ACTION_ANSWER,
    GENUI_PROMPT,
    GENUI_SPEC,
    TURN_SECONDS,
)
from websockets.sync.client import connect

pytest_plugins = ("kit_hub",)
CAPABILITY = {"X-Orbit-Chat-UI": "1"}


def receive_turn(socket, turn):
    end = time.monotonic() + TURN_SECONDS
    frames = []
    while time.monotonic() < end:
        event = json.loads(socket.recv(timeout=end - time.monotonic()))
        if event["id"] == turn:
            frames.append(event)
            if event["event"] in {"error", "chat.completed"}:
                return frames
    raise AssertionError("The invented turn never completed")


def test_generated_ui_is_live_and_in_history_only_for_opted_in_clients(sample_hub):
    http, _ = sample_hub
    address = str(http.base_url).rstrip("/").replace("http", "ws", 1) + "/v1/ws"
    auth = {"Authorization": http.headers["authorization"]}
    turn = str(uuid4())
    with (
        connect(address, additional_headers=auth, open_timeout=TURN_SECONDS) as legacy,
        connect(
            address,
            additional_headers={**auth, **CAPABILITY},
            open_timeout=TURN_SECONDS,
        ) as modern,
    ):
        ready = json.loads(modern.recv(timeout=TURN_SECONDS))
        modern.send(
            json.dumps(
                {
                    "v": 1,
                    "id": turn,
                    "method": "chat.send",
                    "params": {"text": GENUI_PROMPT, "agent_id": AGENT_ID},
                }
            )
        )
        capable = receive_turn(modern, turn)
        old = receive_turn(legacy, turn)
    assert ready["data"].get("chat_ui") is True
    assert capable[-1]["event"] == "chat.completed", capable[-1]
    assert old[-1] == capable[-1]
    notices = [frame["data"] for frame in capable if frame["event"] == "chat.ui"]
    assert len(notices) == 1, capable
    notice = notices[0]
    assert all(frame["event"] != "chat.ui" for frame in old)
    path = f"/v1/sessions/{notice['session_id']}/messages"
    all_parts = http.get(path, headers=CAPABILITY).json()["messages"]
    text_only = http.get(path).json()["messages"]
    assert len(all_parts) == len(text_only) == 2
    answer = all_parts[-1]
    ui = answer.pop("ui")
    assert ui == {
        "id": notice["surface_id"],
        "revision": 1,
        "catalog_version": "1.12.0",
        "spec": GENUI_SPEC,
        "fallback": "Use bay four.",
    }
    assert answer == text_only[-1]
    assert answer["text"] == "Use bay four."


def test_a_mac_returns_a_generated_action_to_the_agent(sample_hub):
    http, _ = sample_hub
    address = str(http.base_url).rstrip("/").replace("http", "ws", 1) + "/v1/ws"
    headers = {"Authorization": http.headers["authorization"], **CAPABILITY}
    initial, submission = str(uuid4()), str(uuid4())
    with connect(address, additional_headers=headers, open_timeout=TURN_SECONDS) as mac:
        mac.send(
            json.dumps(
                {
                    "v": 1,
                    "id": initial,
                    "method": "chat.send",
                    "params": {"text": GENUI_PROMPT, "agent_id": AGENT_ID},
                }
            )
        )
        completed = receive_turn(mac, initial)
        assert completed[-1]["event"] == "chat.completed", completed
        [notice] = [frame["data"] for frame in completed if frame["event"] == "chat.ui"]
        action = {
            "message_id": str(notice["message_id"]),
            "surface_id": notice["surface_id"],
            "revision": notice["revision"],
            "action": "reserve",
            "node_id": "reserve",
            "values": {},
        }
        mac.send(
            json.dumps(
                {
                    "v": 1,
                    "id": submission,
                    "method": "chat.ui.action",
                    "params": {"session_id": notice["session_id"], **action},
                }
            )
        )
        frames = receive_turn(mac, submission)
        [receipt] = [frame for frame in frames if frame["event"] == "chat.ui.action.accepted"]
        assert frames[-1]["event"] == "chat.completed", frames
        assert frames[-1]["data"]["text"] == GENUI_ACTION_ANSWER
    path = f"/v1/sessions/{notice['session_id']}/messages"
    rows = http.get(path, headers=CAPABILITY).json()["messages"]
    [user] = [row for row in rows if row.get("client_id") == submission]
    assert receipt["data"] == {
        "session_id": notice["session_id"],
        "message_id": str(user["id"]),
    }
    assert user["ui_action"] == action
    [legacy] = [
        row for row in http.get(path).json()["messages"] if row.get("client_id") == submission
    ]
    assert "ui_action" not in legacy
    assert legacy["text"].startswith('UI action "reserve" on surface ')
