"""Exercise the installed Hermes gateway with a loopback hub and model."""

import argparse
import json
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Barrier, Event, Thread

import httpx
from websockets.sync.client import connect

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "contracts" / "kit"))

from kit_hub import (
    GENUI_SPEC,
    TURN_SECONDS,
    free_port,
    pair_device,
    prepare,
    run,
    serving,
)
from test_external_agent import send

SUCCESS = "Bay four is reserved for the Birch Workshop."
OTHER = "Cedar Workshop meets in bay six."
CLICKED = "Ada Vale chose bay four."
PREFIX = "Checking Birch Workshop."
PERMISSIONS = (
    "events:read",
    "messages:write",
    "interactions:request",
    "tools:generated_ui",
    "tools:screen",
    "tools:control",
    "tools:devices",
)


class Model(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        self.server.request_headers.append(dict(self.headers))
        if not request.get("stream"):
            data = {
                "id": "fixture",
                "object": "chat.completion",
                "created": 1764720000,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Birch Workshop"},
                    }
                ],
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
            return
        messages = request["messages"]
        user_index = max(i for i, row in enumerate(messages) if row["role"] == "user")
        user = str(messages[user_index]["content"])
        if "Alder failure" in user:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                b'{"error":{"message":"Fixture rejection","type":"invalid_request_error"}}'
            )
            return
        results = [row["content"] for row in messages[user_index + 1 :] if row["role"] == "tool"]
        tools = {row["function"]["name"] for row in request.get("tools", [])}
        if user in ("Birch first", "Cedar parallel") and not results and tools:
            self.server.parallel.wait(TURN_SECONDS)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if user == "Alder stop":
            self.stream({"role": "assistant", "content": PREFIX})
            self.server.release_stop.wait(TURN_SECONDS)
            # Hermes aborts its read on Stop. The provider thread can then see a closed socket.
            with suppress(BrokenPipeError, ConnectionResetError):
                self.stream({"content": "Late text after Stop."})
                self.stream({}, "stop")
                self.wfile.write(b"data: [DONE]\n\n")
            return
        answer, calls = plan(user)
        if len(results) < len(calls) and tools:
            name, arguments = calls[len(results)]
            assert name in tools, (name, tools)
            tool = {"name": name, "arguments": json.dumps(arguments)}
            self.stream(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"fixture-{name}",
                            "type": "function",
                            "function": tool,
                        }
                    ],
                }
            )
            self.stream({}, "tool_calls")
        else:
            self.stream({"role": "assistant", "content": answer})
            self.stream({}, "stop")
        self.wfile.write(b"data: [DONE]\n\n")

    def stream(self, delta, finish=None):
        data = {
            "id": "fixture",
            "object": "chat.completion.chunk",
            "created": 1764720000,
            "model": "gpt-4o",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.flush()


def plan(user):
    if user == "Birch first":
        return SUCCESS, [
            ("fixture_callback", {"when": "first"}),
            ("orbit_windows", {}),
            ("emit_ui", {**GENUI_SPEC, "fallback": "Use bay four."}),
        ]
    if user.startswith("Orbit interface action:"):
        return CLICKED, [
            ("fixture_callback", {"when": "second"}),
            ("fixture_approval", {}),
            (
                "clarify",
                {"questions": [{"question": "Which bay?", "choices": ["Bay four"]}]},
            ),
            (
                "orbit_perform_action",
                {"action": {"tool": "fixture_action", "arguments": {"item": "Tray A"}}},
            ),
        ]
    if user == "Cedar parallel":
        return OTHER, [("orbit_devices", {})]
    return SUCCESS, []


@contextmanager
def model(handler=Model):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.requests = []
        server.request_headers = []
        server.parallel = Barrier(2)
        server.release_stop = Event()
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def fixture_profile(root, provider):
    profile = root / "profile"
    profile.mkdir()
    (profile / ".orbit-test-profile").touch()
    shutil.copytree(
        HERE.parent,
        profile / "plugins" / "orbit",
        ignore=shutil.ignore_patterns("tests", "__pycache__"),
    )
    fixture = profile / "plugins" / "orbit-fixture"
    fixture.mkdir()
    shutil.copyfile(HERE / "fixture_tools.py", fixture / "__init__.py")
    (fixture / "plugin.yaml").write_text("name: orbit-fixture\nversion: 0.1.0\n")
    config = {
        "model": {
            "default": "gpt-4o",
            "provider": "custom",
            "api_mode": "chat_completions",
            "context_length": 128000,
            "base_url": f"http://127.0.0.1:{provider.server_port}/v1",
            "api_key": "fixture-model-only",
        },
        "plugins": {"enabled": ["orbit", "orbit-fixture"]},
        "platforms": {"orbit": {"enabled": True}},
        "platform_toolsets": {"orbit": ["orbit", "orbit-fixture", "clarify"]},
        "tools": {"tool_search": {"enabled": "off"}},
        "streaming": {"enabled": True, "transport": "edit"},
        "display": {"tool_progress": "off"},
        "timezone": "UTC",
    }
    (profile / "config.yaml").write_text(json.dumps(config))
    return profile


def hermes_environment(args, root, profile):
    (root / "home").mkdir(exist_ok=True)
    return {
        "HOME": str(root / "home"),
        "HERMES_HOME": str(profile),
        "HERMES_DISABLE_LAZY_INSTALLS": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(args.hermes_checkout),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.utf8",
        **{
            f"XDG_{key}_HOME": str(root / key.lower())
            for key in ("CACHE", "CONFIG", "DATA", "STATE")
        },
    }


@contextmanager
def hermes(args, root, profile, url, token, *, crash=False, verbosity=1):
    env = {
        **hermes_environment(args, root, profile),
        "ORBIT_ALLOWED_USERS": "orbit-user",
        "ORBIT_HUB_URL": url,
        "ORBIT_AGENT_TOKEN": token,
        "ORBIT_TEST_GATEWAY_VERBOSITY": str(verbosity),
    }
    log = root / "gateway.log"
    with log.open("ab") as output:
        child = subprocess.Popen(
            [str(args.hermes_python), str(HERE / "run_gateway.py")],
            cwd=root,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            yield
        finally:
            if child.poll() is None:
                # Hermes treats an interactive stop as planned and flushes before exit.
                child.send_signal(signal.SIGKILL if crash else signal.SIGINT)
            try:
                status = child.wait(timeout=TURN_SECONDS)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise
            if status != (-signal.SIGKILL if crash else 0):
                sys.stderr.write(log.read_text(errors="replace")[-6000:])
                raise AssertionError(f"Hermes gateway exited with {status}")


class Mac:
    def __init__(self, socket):
        self.socket = socket
        self.backlog = []
        self.actions = 0

    def take(self, event, turn=None):
        def match(frame):
            return frame["event"] == event and (turn is None or frame["id"] == turn)

        while True:
            for index, frame in enumerate(self.backlog):
                if match(frame):
                    return self.backlog.pop(index)["data"]
            frame = json.loads(self.socket.recv(timeout=TURN_SECONDS))
            if frame["event"] == "device.request":
                self.reply(frame["data"])
            elif match(frame):
                return frame["data"]
            elif frame["event"] == "error":
                raise AssertionError(frame)
            else:
                self.backlog.append(frame)

    def send(self, method, **params):
        return send(self.socket, method, **params)

    def turn(self, text, **params):
        return self.send("chat.send", agent_id="birch", text=text, **params)

    def reply(self, request):
        if request["capability"] == "screen_sources":
            result = {"windows": [{"application": "Birch Sketch", "title": "Seed tray"}]}
        else:
            assert request["capability"] == "perform_action", request
            assert request["parameters"]["action"]["arguments"] == {"item": "Tray A"}
            self.actions += 1
            result = {
                "receipt": {
                    "state": "performed",
                    "operation_id": request["request_id"],
                    "tool": "fixture_action",
                    "attempted": True,
                    "driver_receipt": {"ok": True},
                    "retry": "no_repetir",
                }
            }
        self.send("device.reply", request_id=request["request_id"], result=result)


@contextmanager
def fixture_mac(url, paired):
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={
            "Authorization": f"Bearer {paired['token']}",
            "X-Orbit-Chat-UI": "1",
        },
    ) as socket:
        mac = Mac(socket)
        mac.take("ready")
        yield mac


def claimed_grant(url, token, profile, conversation, turn):
    [journal] = (profile / "orbit").glob("*.sqlite3")
    with sqlite3.connect(f"file:{journal}?mode=ro", uri=True) as db:
        [claim_key] = db.execute(
            "SELECT claim_key FROM attempts WHERE conversation=? AND turn=?",
            (conversation, turn),
        ).fetchone()
    response = httpx.post(
        f"{url}/v1/agents/conversations/{conversation}/turns/{turn}/claim",
        json={},
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": claim_key},
        timeout=TURN_SECONDS,
    )
    response.raise_for_status()
    return response.json()["grant"]


def turns(mac, other_mac, provider, url, token, profile):
    a = mac.turn("Birch first")
    b = other_mac.turn("Cedar parallel")
    conversation = mac.take("chat.session", a)["session_id"]
    surface = mac.take("chat.ui", a)
    assert surface["session_id"] == conversation
    assert mac.take("chat.completed", a)["text"] == SUCCESS + "\n\nUse bay four."
    assert other_mac.take("chat.completed", b)["text"] == OTHER
    cedar = [
        request
        for request in provider.requests
        if any(
            item["role"] == "user" and item["content"] == "Cedar parallel"
            for item in request.get("messages", [])
        )
    ]
    assert "Cedar Workshop Mac" in json.dumps(cedar)
    assert "Birch Workshop Mac" not in json.dumps(cedar)
    click = mac.send(
        "chat.ui.action",
        session_id=conversation,
        message_id=str(surface["message_id"]),
        surface_id=surface["surface_id"],
        revision=surface["revision"],
        action="reserve",
        node_id="reserve",
        values={},
    )
    mac.take("chat.ui.action.accepted", click)
    prompt = mac.take("approval.required", click)
    grant = claimed_grant(url, token, profile, conversation, click)
    approval = mac.send(
        "approval.respond",
        session_id=conversation,
        request_id=prompt["request_id"],
        approved=True,
    )
    assert mac.take("interaction.resolved", approval)["applied"]
    prompt = mac.take("clarify.required", click)
    answer = mac.send(
        "clarify.respond",
        session_id=conversation,
        request_id=prompt["request_id"],
        answer="Bay four",
    )
    assert mac.take("interaction.resolved", answer)["applied"]
    assert mac.take("chat.completed", click)["text"] == CLICKED
    assert mac.actions == 1
    serialized = json.dumps(provider.requests)
    for result in (
        "late_rejected",
        "missing_rejected",
        "Seed tray",
        "Bay four",
        "performed",
    ):
        assert result in serialized, result
    broken = mac.turn("Alder failure")
    assert mac.take("error", broken)["refusal"]["cause"] == "hermes_execution_failed"
    stopped = mac.turn("Alder stop")
    stopped_session = mac.take("chat.session", stopped)["session_id"]
    try:
        assert PREFIX in mac.take("chat.delta", stopped)["text"]
        interrupt = mac.send("chat.interrupt", session_id=stopped_session, turn_id=stopped)
        mac.take("chat.interrupted", interrupt)
        assert mac.take("chat.completed", stopped)["status"] == "cancelled"
    finally:
        provider.release_stop.set()
    return conversation, grant


def check_turn_context(mac, http, provider):
    preferences = "/v1/settings/conversation-preferences"
    before = len(provider.requests)
    first, second, directions = (
        "f6-hermes-alder",
        "f6-hermes-birch",
        "f6-hermes-directions",
    )
    persona = {"language": "en", "tone": first, "about_you": ""}
    http.put(preferences, json=persona).raise_for_status()
    turn = mac.turn("Check the Birch workshop hours")
    session = mac.take("chat.session", turn)["session_id"]
    assert mac.take("chat.completed", turn)["text"] == SUCCESS

    instructions = f"/v1/sessions/{session}/instructions"
    http.put(preferences, json={**persona, "tone": second}).raise_for_status()
    http.put(instructions, json={"text": directions}).raise_for_status()
    turn = mac.turn("Check the Birch workshop schedule", session_id=session)
    assert mac.take("chat.completed", turn)["text"] == SUCCESS

    http.put(preferences, json={"language": "auto", "tone": "", "about_you": ""}).raise_for_status()
    http.put(instructions, json={"text": ""}).raise_for_status()
    turn = mac.turn("Finish the Birch workshop schedule", session_id=session)
    assert mac.take("chat.completed", turn)["text"] == SUCCESS

    requests = [item["messages"] for item in provider.requests[before:] if item.get("stream")]
    assert len(requests) == 3
    for messages, current in zip(requests, ((first,), (second, directions), ()), strict=True):
        system = "\n".join(str(row["content"]) for row in messages if row["role"] == "system")
        assert "Birch workshop keeper" in system
        for marker in (first, second, directions):
            assert (marker in system) == (marker in current)
            assert all(
                marker not in str(row["content"]) for row in messages if row["role"] != "system"
            )
    assert all(
        value not in http.get(f"/v1/sessions/{session}/messages").text
        for value in (first, second, directions)
    )
    return first, second, directions


def check_context_privacy(root, profile, markers):
    with sqlite3.connect(profile / "state.db") as db:
        user_messages = json.dumps(
            db.execute("SELECT content FROM messages WHERE role='user'").fetchall()
        )
    logs = [root / "gateway.log", root / "hub/serve.log", *profile.glob("logs/*.log")]
    for marker in markers:
        assert marker not in user_messages
        assert all(marker.encode() not in path.read_bytes() for path in logs if path.is_file())


def exercise(args, root):
    config = prepare(root / "hub", secrets.token_bytes(32))
    pair = run(config, "pair-code").strip()
    flags = [value for permission in PERMISSIONS for value in ("--permission", permission)]
    token = run(
        config, "agents", "add-external", "--id", "birch", "--name", "Birch", *flags
    ).strip()
    port = free_port()
    with model() as provider:
        with serving(config, port=port) as url:
            paired = pair_device(url, pair, "Birch Workshop Mac")
            cedar_pair = run(config, "pair-code").strip()
            other = pair_device(url, cedar_pair, "Cedar Workshop Mac")
            profile = fixture_profile(root, provider)
            (profile / "SOUL.md").write_text("You are the Birch workshop keeper.\n")
            with (
                hermes(args, root, profile, url, token),
                httpx.Client(
                    base_url=url, headers={"Authorization": f"Bearer {paired['token']}"}
                ) as http,
                fixture_mac(url, paired) as mac,
                fixture_mac(url, other) as other_mac,
            ):
                conversation, grant = turns(mac, other_mac, provider, url, token, profile)
                markers = check_turn_context(mac, http, provider)
            check_context_privacy(root, profile, markers)
        with serving(config, port=port) as url, hermes(args, root, profile, url, token):
            with fixture_mac(url, paired) as mac:
                turn = mac.turn("Birch after restart", session_id=conversation)
                assert mac.take("chat.completed", turn)["text"] == SUCCESS
                after_restart = [
                    request["messages"]
                    for request in provider.requests
                    if any(
                        item.get("content") == "Birch after restart"
                        for item in request.get("messages", [])
                    )
                ]
                assert any(
                    any(item.get("content") == "Birch first" for item in messages)
                    for messages in after_restart
                )
            with httpx.Client(
                base_url=url,
                headers={
                    "Authorization": f"Bearer {paired['token']}",
                    "X-Orbit-Chat-UI": "1",
                },
            ) as http:
                history = http.get(f"/v1/sessions/{conversation}/messages").json()["messages"]
                assert sum(row["role"] == "assistant" for row in history) == 3
                assert [row["ui"]["spec"] for row in history if row.get("ui")] == [GENUI_SPEC]
        verify_no_secrets(
            root, profile, [provider.requests, provider.request_headers], (token, grant)
        )

    print(
        "Hermes real: concurrent turns, late callback, Kimen click, approval, clarification, "
        "read and Mac effect, progress, failure, Stop, restart and current system context passed"
    )


def verify_no_secrets(root, profile, requests, markers):
    serialized = json.dumps(requests)
    files = [
        *profile.glob("state.db*"),
        *profile.glob("logs/*.log"),
        *profile.glob("sessions/**/*"),
        root / "gateway.log",
    ]
    for marker in markers:
        assert marker not in serialized
        for file in files:
            if file.is_file():
                assert marker.encode() not in file.read_bytes(), file.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-checkout", type=Path, required=True)
    parser.add_argument("--hermes-python", type=Path, required=True)
    args = parser.parse_args()
    args.hermes_checkout = args.hermes_checkout.absolute()
    args.hermes_python = args.hermes_python.absolute()
    with tempfile.TemporaryDirectory(prefix="orbit-hermes-real-", dir="/tmp") as name:
        exercise(args, Path(name))


if __name__ == "__main__":
    main()
