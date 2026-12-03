"""One external agent speaks to the kit's Mac through the published protocols."""

import importlib.util
import json
import secrets
from pathlib import Path
from uuid import uuid4

import pytest
from kit_hub import TURN_SECONDS, device_client, pair_device, prepare, run, serving
from websockets.sync.client import connect

pytest_plugins = ("kit_hub",)
EXAMPLE = Path(__file__).resolve().parents[2] / "integrations" / "example-agent" / "echo.py"


@pytest.fixture
def external_hub(tmp_path):
    configuration = prepare(tmp_path / "hub", secrets.token_bytes(32))
    code = run(configuration, "pair-code").strip()
    with serving(configuration) as url:
        paired = pair_device(url, code, "Birch Workshop Mac")
        with device_client(url, paired["token"]) as mac:
            yield configuration, mac


def test_external_echo_reaches_the_mac_and_history(external_hub):
    configuration, mac_http = external_hub
    spec = importlib.util.spec_from_file_location("example_echo", EXAMPLE)
    echo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(echo)
    url = str(mac_http.base_url).rstrip("/")
    headers = {"Authorization": mac_http.headers["authorization"]}
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers=headers,
        open_timeout=TURN_SECONDS,
    ) as mac:
        ready = json.loads(mac.recv(timeout=TURN_SECONDS))
        assert ready["event"] == "ready"
        token = run(
            configuration, "agents", "add-external", "--id", "birch", "--name", "Birch"
        ).strip()
        announced = json.loads(mac.recv(timeout=TURN_SECONDS))
        assert announced["event"] == "agents.changed"
        assert any(agent["id"] == "birch" for agent in announced["data"]["agents"])
        settings = mac_http.get("/v1/agents/birch/config")
        assert settings.status_code == 200 and settings.json()["access"]["groups"]["calendar"]
        turn = str(uuid4())
        text = "Ada Vale booked the Birch Workshop."
        mac.send(
            json.dumps(
                {
                    "v": 1,
                    "id": turn,
                    "method": "chat.send",
                    "params": {"text": text, "agent_id": "birch"},
                }
            )
        )
        assert echo.EchoAgent(url, token).step() == 1
        frames = []
        while not frames or frames[-1]["event"] != "chat.completed":
            frame = json.loads(mac.recv(timeout=TURN_SECONDS))
            if frame["id"] == turn:
                assert frame["event"] != "error", frame
                frames.append(frame)
        live = next(frame["data"] for frame in frames if frame["event"] == "chat.delta")
        done = frames[-1]["data"]
        assert live["text"] == done["text"] == "Echo: " + text
        assert done["persisted"] is True
    history = mac_http.get(f"/v1/sessions/{done['session_id']}/messages").json()["messages"]
    assert [(row["role"], row["text"]) for row in history] == [
        ("user", text),
        ("assistant", "Echo: " + text),
    ]
