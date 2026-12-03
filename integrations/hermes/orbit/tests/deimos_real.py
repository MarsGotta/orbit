"""Compare the two Deimos transports against the same isolated Hermes profile."""

import argparse
import json
import math
import secrets
import signal
import sqlite3
import subprocess
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path
from threading import Event, Thread
from time import time_ns

import httpx
from real import (
    GENUI_SPEC,
    PERMISSIONS,
    REPO,
    TURN_SECONDS,
    Mac,
    Model,
    claimed_grant,
    fixture_profile,
    free_port,
    hermes,
    hermes_environment,
    model,
    pair_device,
    prepare,
    run,
    serving,
    verify_no_secrets,
)
from websockets.sync.client import connect

TEXT = "The Birch Workshop model fixture replies."
MEMORY = "F4 synthetic Hermes memory: the observatory is named Alder Lantern."
OLD = "F4 old origin: the workshop uses the cedar ledger."
NEW = "F4 new origin: the workshop uses the birch ledger."
PROGRESS = "Checking the workshop. "
CONTROLS = "F4 controls"
STOP = "F4 stop"
RESTART = "F4 restart in flight"
CLICK = "F4 Kimen click applied."
AGENT = "deimos"


class DeimosModel(Model):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        if not request.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "id": "fixture",
                        "object": "chat.completion",
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {
                                    "role": "assistant",
                                    "content": "The workshop",
                                },
                            }
                        ],
                    }
                ).encode()
            )
            return
        messages = request["messages"]
        user_index = max(i for i, row in enumerate(messages) if row["role"] == "user")
        text = str(messages[user_index]["content"])
        available = {item["function"]["name"] for item in request.get("tools", [])}
        calls = self.calls(text, available)
        results = [row for row in messages[user_index + 1 :] if row["role"] == "tool"]
        if text.endswith(("F4 old overlap", "F4 new overlap")):
            self.server.parallel.wait(TURN_SECONDS)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if len(results) < len(calls):
            name, arguments = calls[len(results)]
            self.stream(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"fixture-{name}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                }
            )
            self.stream({}, "tool_calls")
        else:
            self.stream({"role": "assistant", "content": PROGRESS})
            with suppress(BrokenPipeError, ConnectionResetError):
                if STOP in text or RESTART in text:
                    assert self.server.release_stop.wait(TURN_SECONDS)
                self.stream({"content": CLICK if "Orbit interface action:" in text else TEXT})
                self.stream({}, "stop")
        with suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(b"data: [DONE]\n\n")

    def calls(self, text, available):
        if "F4 Kimen" in text:
            return (
                [("emit_ui", {**GENUI_SPEC, "fallback": "Use bay four."})]
                if "emit_ui" in available
                else []
            )
        if CONTROLS not in text:
            return []
        action = {"action": {"tool": "fixture_action", "arguments": {"item": "Tray A"}}}
        return [
            (next(name for name in available if name.endswith(suffix)), args)
            for suffix, args in (
                ("fixture_approval", {}),
                (
                    "clarify",
                    {"questions": [{"question": "Which bay?", "choices": ["Bay four"]}]},
                ),
                ("orbit_windows", {}),
                ("orbit_perform_action", action),
            )
        ]


@contextmanager
def websocket_hermes(args, root, profile, port, credential):
    command = [
        str(args.hermes_python),
        "-m",
        "hermes_cli.main",
        "serve",
        "--isolated",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    env = {
        **hermes_environment(args, root, profile),
        "HERMES_DASHBOARD_SESSION_TOKEN": credential,
        "PYTHONUNBUFFERED": "1",
    }
    child = subprocess.Popen(
        command,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    ready = Event()
    log = root / "websocket.log"

    def consume():
        with log.open("w") as output:
            for line in child.stdout:
                output.write(line)
                if f"HERMES_BACKEND_READY port={port}" in line:
                    ready.set()
        ready.set()

    reader = Thread(target=consume)
    reader.start()
    try:
        assert ready.wait(TURN_SECONDS) and child.poll() is None, log.read_text()[-4000:]
        yield
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=TURN_SECONDS)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        finally:
            reader.join()
            child.stdout.close()


class DeimosMac(Mac):
    def turn(self, text, **params):
        return self.send("chat.send", text=text, **params)


@contextmanager
def mac_at(url, device):
    auth = {"Authorization": f"Bearer {device['token']}", "X-Orbit-Chat-UI": "1"}
    with connect(url.replace("http", "ws", 1) + "/v1/ws", additional_headers=auth) as socket:
        mac = DeimosMac(socket)
        yield mac, mac.take("ready"), auth


def configure(root, profile, ws_port, hub_port, credential):
    config = prepare(root / "hub", secrets.token_bytes(32))
    data = config.read_text().split("[[agents]]", 1)[0].splitlines()
    config.write_text(
        "\n".join(
            f'hermes_url = "http://127.0.0.1:{ws_port}"'
            if line.startswith("hermes_url =")
            else line
            for line in data
        )
        + '\n[[agents]]\nid = "deimos"\nname = "Deimos"\nkind = "hermes"\nprofile = "default"\n'
    )
    path = config.parent / "hermes-credential"
    path.write_text(credential)
    # The existing WebSocket route uses the stock stdio translator.
    translator = config.parent / "orbit-mcp.toml"
    _, suffix = translator.read_text().split("\n", 1)
    translator.write_text(
        f'hub_url = "http://127.0.0.1:{hub_port}"\n'
        + 'default_device = "Birch Workshop Mac"\n'
        + "\n".join(line for line in suffix.splitlines() if not line.startswith("default_device"))
        + "\n"
    )
    settings = json.loads((profile / "config.yaml").read_text())
    settings["toolsets"] = ["orbit-fixture", "clarify"]
    settings["mcp_servers"] = {
        "orbit_legacy": {
            "command": str(REPO / "server/.venv/bin/orbit-mcp"),
            "env": {"ORBIT_MCP_CONFIG": str(translator), "ORBIT_MCP_AGENT": AGENT},
        }
    }
    settings["memory"] = {"memory_enabled": True, "user_profile_enabled": False}
    settings["logging"] = {"level": "WARNING"}
    (profile / "config.yaml").write_text(json.dumps(settings))
    (profile / "memories").mkdir()
    (profile / "memories" / "MEMORY.md").write_text(MEMORY)
    return config


def answer(mac, text, session=None):
    turn = mac.turn(text, **({"session_id": session} if session else {}))
    chat = mac.take("chat.session", turn)["session_id"]
    assert session is None or chat == session
    delta = mac.take("chat.delta", turn)
    first = time_ns()
    assert delta["session_id"] == chat and delta["text"]
    final = mac.take("chat.completed", turn)
    assert final["session_id"] == chat and final["text"] == PROGRESS + TEXT, final
    return chat, (first, time_ns())


def measure(samples):
    return [
        round(sorted(samples)[math.ceil(len(samples) * fraction) - 1], 3)
        for fraction in (0.50, 0.95, 0.99, 1.0)
    ]


def streams(mac, config, samples, transport):
    observed = [answer(mac, f"F4 latency sample {index}") for index in range(samples)]
    path = config.parent / "data/hub.sqlite3"
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        timings = []
        for chat, (first, final) in observed:
            [admitted] = db.execute(
                "SELECT created_at_ms FROM messages WHERE session_id=? AND role='user'", (chat,)
            ).fetchone()
            timings.append((first / 1e6 - admitted, final / 1e6 - admitted))
    first, total = zip(*timings)
    print(
        f"{transport}: n={samples} ms p50/p95/p99/max first={measure(first)} total={measure(total)}",
        flush=True,
    )


def change_transport(config, *, plugin):
    current = config.read_text().split('hermes_agents_v1_agent = "deimos"\n', 1)[-1]
    config.write_text(('hermes_agents_v1_agent = "deimos"\n' if plugin else "") + current)


def stored_binding(config, session):
    path = config.parent / "data/hub.sqlite3"
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        return db.execute(
            "SELECT stored_id,external_installation_id FROM sessions WHERE id=?", (session,)
        ).fetchone()


def check_context(provider, followup, expected, excluded):
    matches = [
        request["messages"]
        for request in provider.requests
        if followup in str(request.get("messages", [{}])[-1].get("content", ""))
    ]
    assert len(matches) == 1, (followup, len(matches))
    context = json.dumps(matches[0], ensure_ascii=False)
    assert expected in context and excluded not in context and MEMORY in context


def controls(mac, provider):
    prior = mac.actions
    before = len(provider.requests)
    turn = mac.turn(CONTROLS)
    conversation = mac.take("chat.session", turn)["session_id"]
    approval = mac.take("approval.required", turn)
    decision = mac.send(
        "approval.respond",
        session_id=conversation,
        request_id=approval["request_id"],
        turn_id=turn,
        approved=True,
    )
    confirmed = mac.take("interaction.resolved", decision)
    assert confirmed["applied"] is True, confirmed
    question = mac.take("clarify.required", turn)
    decision = mac.send(
        "clarify.respond",
        session_id=conversation,
        request_id=question["request_id"],
        answer="Bay four",
    )
    answered = mac.take("interaction.resolved", decision)
    assert answered["applied"] is True, answered
    final = mac.take("chat.completed", turn)
    assert final["text"] == PROGRESS + TEXT and mac.actions == prior + 1, final
    tool_results = json.dumps(
        [
            row["content"]
            for request in provider.requests[before:]
            for row in request["messages"]
            if row["role"] == "tool"
        ]
    )
    for result in ("Seed tray", "Bay four", "performed"):
        assert result in tool_results, result
    return conversation


def stop(mac, provider, *, plugin):
    provider.release_stop.clear()
    turn = mac.turn(STOP)
    conversation = mac.take("chat.session", turn)["session_id"]
    try:
        delta = mac.take("chat.delta", turn)["text"]
        assert delta.startswith(PROGRESS.rstrip()), delta
        interrupted = mac.send("chat.interrupt", session_id=conversation, turn_id=turn)
        mac.take("chat.interrupted", interrupted)
        if not plugin:
            provider.release_stop.set()
        final = mac.take("chat.completed", turn)
    finally:
        provider.release_stop.set()
    expected = "cancelled" if plugin else "interrupted"
    assert final["status"] == expected and TEXT not in final["text"], final


def kimen(mac, provider, plugin):
    turn = mac.turn("F4 Kimen")
    conversation = mac.take("chat.session", turn)["session_id"]
    if not plugin:
        assert mac.take("chat.completed", turn)["text"] == PROGRESS + TEXT
        request = next(
            request
            for request in reversed(provider.requests)
            if request.get("stream") and "F4 Kimen" in str(request["messages"][-1])
        )
        assert all(tool["function"]["name"] != "emit_ui" for tool in request.get("tools", []))
        return
    surface = mac.take("chat.ui", turn)
    assert surface["session_id"] == conversation
    mac.take("chat.completed", turn)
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
    assert mac.take("chat.completed", click)["text"] == PROGRESS + CLICK


def concurrent(mac, old, new, provider):
    a = mac.turn("F4 old overlap", session_id=old)
    b = mac.turn("F4 new overlap", session_id=new)
    assert mac.take("chat.session", a)["session_id"] == old
    assert mac.take("chat.session", b)["session_id"] == new
    assert mac.take("chat.completed", a)["session_id"] == old
    assert mac.take("chat.completed", b)["session_id"] == new
    check_context(provider, "F4 old overlap", OLD, NEW)
    check_context(provider, "F4 new overlap", NEW, OLD)


def check_history(url, auth, conversation, expected):
    response = httpx.get(f"{url}/v1/sessions/{conversation}/messages", headers=auth)
    response.raise_for_status()
    messages = response.json()["messages"]
    ids = [row["id"] for row in messages]
    assert ids == sorted(set(ids))
    assert [row["role"] for row in messages] == ["user", "assistant"] * len(expected)
    assert [row["text"] for row in messages if row["role"] == "user"] == expected
    return ids


def adoption_probe(mac, config, provider, old):
    # A user message is the existing plugin's entry point. Test the native
    # Hermes resume command through it, in a separate disposable conversation.
    stored_id, installation = stored_binding(config, old)
    assert installation is None
    command = "/resume " + stored_id
    candidate, _ = answer(mac, command)
    answer(mac, "F4 after adoption attempt", candidate)
    check_context(provider, "F4 after adoption attempt", command, OLD)
    print(
        "history probe: /resume was ordinary plugin input; old transcript absent, profile memory present",
        flush=True,
    )


def crash_in_flight(args, root, profile, url, token, device, session, provider):
    provider.release_stop.clear()
    try:
        with (
            hermes(args, root, profile, url, token, crash=True, verbosity=0),
            mac_at(url, device) as (mac, _, _),
        ):
            turn = mac.turn(RESTART, session_id=session)
            assert mac.take("chat.session", turn)["session_id"] == session
            delta = mac.take("chat.delta", turn)["text"]
            assert delta.startswith(PROGRESS.rstrip()), delta
            grant = claimed_grant(url, token, profile, session, turn)
    finally:
        provider.release_stop.set()
    return turn, grant


def exercise(args, root):
    port, ws_port = free_port(), free_port()
    credential = secrets.token_urlsafe(32)
    with model(DeimosModel) as provider:
        profile = fixture_profile(root, provider)
        config = configure(root, profile, ws_port, port, credential)
        code = run(config, "pair-code").strip()
        with websocket_hermes(args, root, profile, ws_port, credential):
            with serving(config, port=port) as url:
                device = pair_device(url, code, "Birch Workshop Mac")
                with mac_at(url, device) as (mac, roster, auth):
                    old, _ = answer(mac, OLD)
                    answer(mac, "F4 old context check", old)
                    check_context(provider, "F4 old context check", OLD, NEW)
                    baseline_ids = check_history(url, auth, old, [OLD, "F4 old context check"])
                    controls(mac, provider)
                    kimen(mac, provider, plugin=False)
                    stop(mac, provider, plugin=False)
                    streams(mac, config, args.samples, "hermes-websocket")
            flags = [value for permission in PERMISSIONS for value in ("--permission", permission)]
            token = run(config, "agents", "attach-external", AGENT, *flags).strip()
            change_transport(config, plugin=True)
            with (
                serving(config, port=port) as url,
                hermes(args, root, profile, url, token, verbosity=0),
                mac_at(url, device) as (mac, selected, auth),
            ):
                assert selected["agents"] == roster["agents"]
                assert selected["default_agent_id"] == roster["default_agent_id"] == AGENT
                new, _ = answer(mac, NEW)
                answer(mac, "F4 new context check", new)
                check_context(provider, "F4 new context check", NEW, OLD)
                concurrent(mac, old, new, provider)
                check_history(url, auth, new, [NEW, "F4 new context check", "F4 new overlap"])
                cutover_ids = check_history(
                    url, auth, old, [OLD, "F4 old context check", "F4 old overlap"]
                )
                assert cutover_ids[: len(baseline_ids)] == baseline_ids
                controls(mac, provider)
                kimen(mac, provider, plugin=True)
                stop(mac, provider, plugin=True)
                adoption_probe(mac, config, provider, old)
                streams(mac, config, args.samples, "agents-v1")
                interrupted, _ = answer(mac, "F4 separate crash fixture")
                interrupted_binding = stored_binding(config, interrupted)
                assert interrupted_binding[1] is not None
            with serving(config, port=port) as url:
                lost, grant = crash_in_flight(
                    args, root, profile, url, token, device, interrupted, provider
                )
            with (
                serving(config, port=port) as url,
                mac_at(url, device) as (mac, _, _),
                hermes(args, root, profile, url, token, verbosity=0),
            ):
                uncertain = mac.take("error", lost)
                assert uncertain["code"] == "outcome_unknown", uncertain
                assert uncertain["refusal"]["cause"] == "hermes_execution_interrupted"
                followup = mac.turn("F4 refusal during reconciliation", session_id=interrupted)
                refusal = mac.take("error", followup)
                assert refusal["code"] == "turn_outcome_unknown", refusal
                assert stored_binding(config, interrupted) == interrupted_binding
            change_transport(config, plugin=False)
            with (
                serving(config, port=port) as url,
                mac_at(url, device) as (mac, _, auth),
                hermes(args, root, profile, url, token, verbosity=0),
            ):
                answer(mac, "F4 new pinned", new)
                answer(mac, "F4 old after rollback", old)
                legacy, _ = answer(mac, "F4 new after rollback")
                assert legacy not in {old, new}
                assert stored_binding(config, legacy)[1] is None
                assert stored_binding(config, new)[1] == interrupted_binding[1]
                assert stored_binding(config, interrupted) == interrupted_binding
                check_context(provider, "F4 new pinned", NEW, OLD)
                check_context(provider, "F4 old after rollback", OLD, NEW)
                rollback_ids = check_history(
                    url,
                    auth,
                    old,
                    [OLD, "F4 old context check", "F4 old overlap", "F4 old after rollback"],
                )
                assert rollback_ids[: len(cutover_ids)] == cutover_ids
            calls = [
                request
                for request in provider.requests
                if request.get("stream") and RESTART in str(request["messages"][-1])
            ]
            assert len(calls) == 1
            verify_no_secrets(root, profile, provider.requests, (token, credential, grant))
            diagnostics = (
                root / "websocket.log",
                root / "hub/serve.log",
                root / "gateway.log",
                *sorted((profile / "logs").glob("*.log*")),
            )
            markers = {
                "agents-v1 credential": token,
                "WebSocket credential": credential,
                "grant": grant,
                "WebSocket prompt": OLD,
                "plugin prompt": NEW,
                "Hermes memory": MEMORY,
            }
            hits = [
                (path.name, label)
                for path in diagnostics
                for label, marker in markers.items()
                if marker in path.read_text(errors="replace")
            ]
            assert not hits, hits
    print(
        "Deimos real: shared roster, text, cards and receipts, tools, Stop, "
        "Kimen comparison, history, concurrent turns, crash recovery and rollback passed",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-checkout", type=Path, required=True)
    parser.add_argument("--hermes-python", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    args.hermes_checkout = args.hermes_checkout.absolute()
    args.hermes_python = args.hermes_python.absolute()
    with tempfile.TemporaryDirectory(prefix="orbit-deimos-real-", dir="/tmp") as name:
        exercise(args, Path(name))
