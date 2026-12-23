"""One external agent speaks to the kit's Mac through the published protocols."""

import importlib.util
import json
import secrets
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from uuid import uuid4

import pytest
from kit_hub import (
    GENUI_SPEC,
    TURN_SECONDS,
    _service,
    device_client,
    pair_device,
    prepare,
    run,
    serving,
    tone_wav,
    transcription_service,
)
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


def echo_consumer(configuration, url, *, permissions):
    spec = importlib.util.spec_from_file_location("example_echo", EXAMPLE)
    echo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(echo)
    flags = [part for permission in permissions for part in ("--permission", permission)]
    token = run(
        configuration, "agents", "add-external", "--id", "birch", "--name", "Birch", *flags
    ).strip()
    return echo.EchoAgent(url, token)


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
        # The person's Macs come right after `ready` (hub-v1 «devices»).
        assert json.loads(mac.recv(timeout=TURN_SECONDS))["event"] == "devices"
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


def send(mac, method, *, frame_id=None, **params):
    turn = frame_id if frame_id is not None else str(uuid4())
    mac.send(json.dumps({"v": 1, "id": turn, "method": method, "params": params}))
    return turn


def receive(mac, event, turn):
    while True:
        frame = json.loads(mac.recv(timeout=TURN_SECONDS))
        if frame["id"] == turn:
            assert frame["event"] != "error", frame
            if frame["event"] == event:
                return frame["data"]


def start(mac, agent):
    turn = send(mac, "chat.send", agent_id="birch", text="Find Ada Vale's workshop.")
    session = receive(mac, "chat.session", turn)["session_id"]
    [event] = agent.request("/events?wait=0")["events"]
    assert (event["conversation_id"], event["turn_id"]) == (session, turn)
    path = f"/conversations/{session}/turns/{turn}"
    grant = agent.request(path + "/claim", {}, str(uuid4()))["grant"]
    return session, turn, path, grant


def output(agent, path, grant, kind, key=None, **data):
    return agent.request(
        path + "/outputs", {"grant": grant, "type": kind, **data}, key or str(uuid4())
    )


@pytest.fixture
def ui_clients(external_hub):
    configuration, http = external_hub
    url = str(http.base_url).rstrip("/")
    agent = echo_consumer(
        configuration,
        url,
        permissions=("events:read", "messages:write", "ui:write", "interactions:request"),
    )
    capable = {"Authorization": http.headers["authorization"], "X-Orbit-Chat-UI": "1"}
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers=capable,
        open_timeout=TURN_SECONDS,
    ) as mac:
        assert json.loads(mac.recv(timeout=TURN_SECONDS))["event"] == "ready"
        yield http, mac, agent


def test_surface_and_validated_click_start_one_new_turn(ui_clients):
    http, mac, agent = ui_clients
    session, turn, path, grant = start(mac, agent)
    key = str(uuid4())
    surface = output(
        agent, path, grant, "ui.publish", key, spec=GENUI_SPEC, fallback="Use bay four."
    )
    assert (
        output(agent, path, grant, "ui.publish", key, spec=GENUI_SPEC, fallback="Use bay four.")
        == surface
    )
    notice = receive(mac, "chat.ui", turn)
    assert notice["surface_id"] == surface["surface_id"]
    text = output(agent, path, grant, "message", text="Ada Vale's workshop is ready.")
    assert text["message_id"] == str(notice["message_id"])
    output(agent, path, grant, "turn.finished", status="completed")
    assert (
        receive(mac, "chat.completed", turn)["text"]
        == "Ada Vale's workshop is ready.\n\nUse bay four."
    )
    [_, answer] = http.get(
        f"/v1/sessions/{session}/messages", headers={"X-Orbit-Chat-UI": "1"}
    ).json()["messages"]
    assert answer["ui"]["spec"] == GENUI_SPEC
    action = {
        "message_id": str(notice["message_id"]),
        "surface_id": surface["surface_id"],
        "revision": surface["revision"],
        "action": "reserve",
        "node_id": "reserve",
        "values": {},
    }
    stale = send(mac, "chat.ui.action", session_id=session, **{**action, "revision": 0})
    while True:
        frame = json.loads(mac.recv(timeout=TURN_SECONDS))
        if frame["id"] == stale:
            assert frame["data"]["code"] == "ui_action_revision"
            break
    assert agent.request("/events")["events"] == []
    click = send(mac, "chat.ui.action", session_id=session, **action)
    receive(mac, "chat.ui.action.accepted", click)
    mac.send(
        json.dumps(
            {
                "v": 1,
                "id": click,
                "method": "chat.ui.action",
                "params": {"session_id": session, **action},
            }
        )
    )
    receive(mac, "chat.ui.action.accepted", click)
    [event] = agent.request("/events")["events"]
    assert (event["type"], event["turn_id"], event["conversation_id"]) == (
        "ui.action",
        click,
        session,
    )
    assert event["data"] == action
    assert agent.step(wait=0) == 1
    assert receive(mac, "chat.completed", click)["text"] == "Echo: reserve"


@pytest.mark.parametrize("kind", ["approval", "clarification"])
def test_card_waits_for_the_agents_receipt(ui_clients, kind):
    _, mac, agent = ui_clients
    session, turn, path, grant = start(mac, agent)
    approval = kind == "approval"
    data = (
        {"description": "Reserve a seat for Ada Vale?"}
        if approval
        else {
            "questions": [
                {"qid": "bay", "question": "Which bay?"},
                {"qid": "time", "question": "What time?"},
            ],
        }
    )
    key = str(uuid4())
    request = output(agent, path, grant, kind + ".request", key, **data)
    assert output(agent, path, grant, kind + ".request", key, **data) == request
    card = receive(mac, "approval.required" if approval else "clarify.required", turn)
    expected = (
        [({"approved": True}, {"choice": "once"}, [])]
        if approval
        else [
            (
                {"question_id": "bay", "answer": "Bay four"},
                {"question_id": "bay", "answer": "Bay four"},
                ["time"],
            ),
            (
                {"question_id": "time", "answer": "10:00"},
                {"question_id": "time", "answer": "10:00"},
                [],
            ),
        ]
    )
    cursor = None
    for params, answer, remaining in expected:
        decision = send(
            mac,
            "approval.respond" if approval else "clarify.respond",
            session_id=session,
            request_id=card["request_id"],
            **params,
        )
        event_query = "/events?wait=5" + (f"&after={cursor}" if cursor else "")
        page = agent.request(event_query)
        cursor = page["cursor"]
        [event] = page["events"]
        assert (event["type"], event["turn_id"], event["conversation_id"]) == (
            kind + ".responded",
            turn,
            session,
        )
        assert event["data"] == {"request_id": request["request_id"], **answer}
        observation = send(mac, "chat.observe", session_id=session)
        while True:
            frame = json.loads(mac.recv(timeout=TURN_SECONDS))
            assert frame["id"] != decision, frame
            if frame["id"] == observation:
                assert (
                    frame["data"]["sessions"][0]["pending"][0]["request_id"] == card["request_id"]
                )
                break
        receipt = {"request_id": request["request_id"], "applied": True}
        if "question_id" in answer:
            receipt["question_id"] = answer["question_id"]
        accepted = output(agent, path, grant, "interaction.receipt", **receipt)
        assert accepted["applied"] is True and accepted["remaining"] == remaining
        resolved = receive(mac, "interaction.resolved", decision)
        assert resolved["applied"] is True
        assert resolved.get("remaining", []) == remaining
    output(agent, path, grant, "turn.finished", status="completed")
    receive(mac, "chat.completed", turn)


class VoiceProvider(BaseHTTPRequestHandler):
    MODEL = "kit-voice"
    VOICE = "cedar-fixture"
    CLIP = b"ID3synthetic-orbit-clip"

    def do_GET(self):
        if self.path != "/v1/models":
            self.send_error(404)
            return
        self.answer("application/json", json.dumps({"data": [{"id": self.MODEL}]}).encode())

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        expected = {
            "model": self.MODEL,
            "voice": self.VOICE,
            "input": "Echo: " + self.server.text,
            "response_format": "mp3",
        }
        if self.path != "/v1/audio/speech" or request != expected:
            self.send_error(422)
            return
        self.answer("audio/mpeg", self.CLIP)

    def answer(self, mime, body):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.mark.parametrize("call", [True, False], ids=["call", "voice-note"])
def test_mac_0171_audio_with_the_external_echo(tmp_path, call):
    phrase = "Ada Vale booked the Birch Workshop."
    with transcription_service(phrase) as stt, _service(VoiceProvider, phrase) as tts:
        configuration = prepare(tmp_path / "hub", secrets.token_bytes(32), transcription=stt)
        code = run(configuration, "pair-code").strip()
        with serving(configuration) as url:
            paired = pair_device(url, code, "Birch Workshop Mac")
            echo = echo_consumer(configuration, url, permissions=("events:read", "messages:write"))
            with device_client(url, paired["token"]) as http:
                provision_voice(http, tts)
                assert (
                    http.put(
                        "/v1/settings/conversation-preferences",
                        json={
                            "language": "en",
                            "tone": "Brief",
                            "about_you": "I run Birch Workshop.",
                        },
                    ).status_code
                    == 200
                )
                echo_voice_turn(http, url, echo, phrase, call)


def provision_voice(http, provider_url):
    result = http.put(
        "/v1/settings/ai/providers/cedar",
        json={
            "name": "Cedar Fixture",
            "kind": "api",
            "base_url": provider_url,
            "models": [{"id": VoiceProvider.MODEL, "capabilities": ["speech"]}],
        },
    )
    assert result.status_code == 200, result.text
    result = http.put(
        "/v1/settings/ai/voices/cedar",
        json={
            "provider_id": "cedar",
            "model": VoiceProvider.MODEL,
            "voice": VoiceProvider.VOICE,
        },
    )
    assert result.status_code == 200, result.text
    result = http.put("/v1/settings/ai/default-voice", json={"voice_id": "cedar"})
    assert result.status_code == 200, result.text


def echo_voice_turn(http, url, echo, phrase, call):
    heard = http.post("/v1/audio/transcribe", content=tone_wav())
    assert heard.status_code == 200, heard.text
    assert heard.json() == {"text": phrase}
    options = {"call_active": True} if call else {"voice": {"duration_ms": 1500}}
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={"Authorization": http.headers["authorization"]},
        open_timeout=TURN_SECONDS,
    ) as mac:
        ready = json.loads(mac.recv(timeout=TURN_SECONDS))
        [agent] = [entry for entry in ready["data"]["agents"] if entry["id"] == "birch"]
        assert "voice" in agent["capabilities"]
        turn = send(mac, "chat.send", agent_id="birch", text=phrase, **options)
        session = receive(mac, "chat.session", turn)["session_id"]
        [event] = echo.request("/events?wait=0")["events"]
        assert (event["conversation_id"], event["turn_id"]) == (session, turn)
        assert event["data"]["text"] == phrase
        context = "ongoing voice call" if call else "transcribed voice note"
        assert event["data"]["context"].startswith(f"[Orbit · Birch Workshop Mac · {context}]")
        assert echo.step() == 1
        completed = receive(mac, "chat.completed", turn)
        assert completed["persisted"]
        assert completed["text"] == "Echo: " + phrase
    audio = http.post("/v1/audio/speech", json={"agent_id": "birch", "text": completed["text"]})
    assert audio.status_code == 200, audio.text
    assert audio.headers["Content-Type"] == "audio/mpeg"
    assert audio.headers["X-Orbit-Speech-Kind"] == "clip"
    assert audio.headers["X-Orbit-Speech-Provider"] == VoiceProvider.MODEL
    assert audio.content == VoiceProvider.CLIP


def test_mac_0171_keeps_deimos_and_its_voice_across_transport_selection(tmp_path):
    phrase = "Ada Vale booked the Birch Workshop."
    with transcription_service(phrase) as stt, _service(VoiceProvider, phrase) as tts:
        configuration = prepare(tmp_path / "hub", secrets.token_bytes(32), transcription=stt)
        # With no named agents, the Mac already knows Hermes Deimos as "default".
        configuration.write_text(configuration.read_text().split("[[agents]]", 1)[0])
        code = run(configuration, "pair-code").strip()
        token = run(configuration, "agents", "attach-external", "default").strip()
        assert len(token.splitlines()) == 1
        with serving(configuration) as url:
            paired = pair_device(url, code, "Birch Workshop Mac")
            with device_client(url, paired["token"]) as http:
                provision_voice(http, tts)
                response = http.put("/v1/agents/default/voice", json={"voice_id": "cedar"})
                assert response.status_code == 204, response.text
                before = deimos_voice_ready(url, http, phrase)

        configuration.write_text('hermes_agents_v1_agent = "default"\n' + configuration.read_text())
        with serving(configuration) as url, device_client(url, paired["token"]) as http:
            assert deimos_voice_ready(url, http, phrase) == before


def deimos_voice_ready(url, http, phrase):
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={"Authorization": http.headers["authorization"]},
        open_timeout=TURN_SECONDS,
    ) as mac:
        frame = json.loads(mac.recv(timeout=TURN_SECONDS))
        assert frame["event"] == "ready"
        ready = frame["data"]
    [agent] = ready["agents"]
    assert (ready["default_agent_id"], agent["id"], agent["name"], agent["kind"]) == (
        "default",
        "default",
        "Deimos",
        "hermes",
    )
    assert "voice" in agent["capabilities"]
    heard = http.post("/v1/audio/transcribe", content=tone_wav())
    assert heard.status_code == 200 and heard.json() == {"text": phrase}
    audio = http.post("/v1/audio/speech", json={"agent_id": "default", "text": "Echo: " + phrase})
    assert audio.status_code == 200 and audio.content == VoiceProvider.CLIP
    assert audio.headers["X-Orbit-Speech-Kind"] == "clip"
    assert audio.headers["X-Orbit-Speech-Provider"] == VoiceProvider.MODEL
    return agent


def test_external_inputs_keep_the_settings_at_admission(ui_clients):
    http, mac, echo = ui_clients
    model_inputs = []

    def fixture_model(text, *, system_prompt):
        model_inputs.append((text, system_prompt))
        return "Echo: " + text

    echo.reply = fixture_model
    route = "/v1/settings/conversation-preferences"
    prefs = {
        "language": "en",
        "tone": "orbitzq-alder-style",
        "about_you": "orbitzq-alder-profile",
    }
    assert http.put(route, json=prefs).status_code == 200
    session, turn, path, grant = start(mac, echo)
    notice = output(echo, path, grant, "ui.publish", spec=GENUI_SPEC, fallback="Bay four.")
    receive(mac, "chat.ui", turn)
    output(echo, path, grant, "message", text="The workshop has space.")
    output(echo, path, grant, "turn.finished", status="completed")
    receive(mac, "chat.completed", turn)

    instructions = f"/v1/sessions/{session}/instructions"
    assert http.put(instructions, json={"text": "orbitzq-birch-directions"}).status_code == 200
    next_turn = send(mac, "chat.send", session_id=session, text="Open the workshop.")
    receive(mac, "chat.session", next_turn)
    [queued] = echo.request("/events?wait=0")["events"]
    assert queued["orbit_context"]["version"] == 1
    original = queued["orbit_context"]["system_prompt"]
    assert "Reply in English" in original and "orbitzq-alder-profile" in original
    assert "orbitzq-birch-directions" in original

    assert (
        http.put(
            route, json={**prefs, "tone": "orbitzq-cedar-style", "language": "auto"}
        ).status_code
        == 200
    )
    assert http.put(instructions, json={"text": ""}).status_code == 200
    [same] = echo.request("/events?wait=0")["events"]
    assert same == queued
    assert echo.step(wait=0) == 1
    receive(mac, "chat.completed", next_turn)

    # The click UUID is persisted as client_id and contains the former privacy marker.
    click = send(
        mac,
        "chat.ui.action",
        frame_id="000000f6-0000-4000-8000-000000000002",
        session_id=session,
        message_id=str(notice["message_id"]),
        surface_id=notice["surface_id"],
        revision=notice["revision"],
        action="reserve",
        node_id="reserve",
        values={},
    )
    receive(mac, "chat.ui.action.accepted", click)
    [action] = echo.request("/events?wait=0")["events"]
    current = action["orbit_context"]["system_prompt"]
    assert action["type"] == "ui.action" and action["orbit_context"]["version"] == 1
    assert "orbitzq-cedar-style" in current and "orbitzq-alder-profile" in current
    assert "orbitzq-alder-style" not in current and "orbitzq-birch-directions" not in current
    assert "Reply in" not in current
    assert "orbitzq-" not in json.dumps(action["data"])
    assert echo.step(wait=0) == 1
    assert receive(mac, "chat.completed", click)["text"] == "Echo: reserve"
    assert model_inputs == [("Open the workshop.", original), ("reserve", current)]
    history = http.get(f"/v1/sessions/{session}/messages").text
    assert click in history
    assert "orbitzq-" not in history
