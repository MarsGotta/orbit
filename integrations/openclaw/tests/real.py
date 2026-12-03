"""Run an installed OpenClaw against an isolated Orbit hub and loopback model."""

import argparse
import json
import os
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path
from threading import Barrier, Event, Thread

import httpx
from websockets.sync.client import connect

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "contracts" / "kit"))

from fixture_http import (
    BIRCH,
    CEDAR,
    CLICKED,
    CLEARED,
    CLEARED_REPLY,
    DRAFT,
    FALLBACK,
    FIRST,
    MODEL,
    PARALLEL,
    STOP,
    AgentProxy,
    Model,
    service,
)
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

PERMISSIONS = (
    "events:read",
    "messages:write",
    "ui:write",
    "interactions:request",
    "tools:screen",
)


def fixture_config(root, model_url):
    plugin = root / "plugin"
    shutil.copytree(HERE.parent / "orbit", plugin)
    shutil.copy2(HERE / "late-callback.mjs", plugin)
    package = plugin / "package.json"
    manifest = json.loads(package.read_text())
    manifest["openclaw"]["extensions"] = ["./late-callback.mjs"]
    package.write_text(json.dumps(manifest))
    return {
        "gateway": {
            "mode": "local",
            "bind": "loopback",
            "auth": {"mode": "token", "token": "fixture-gateway"},
        },
        "channels": {"orbit": {"enabled": True}},
        "plugins": {
            "allow": ["orbit", "openai"],
            "load": {"paths": [str(plugin)]},
            "entries": {"orbit": {"enabled": True}},
            "slots": {"memory": "none"},
        },
        "agents": {
            "defaults": {
                "workspace": str(root / "workspace"),
                "model": "fixture/" + MODEL,
                "skipBootstrap": True,
                "heartbeat": {"every": "0m"},
            }
        },
        "models": {
            "mode": "replace",
            "providers": {
                "fixture": {
                    "baseUrl": model_url + "/v1",
                    "apiKey": "fixture-model-key",
                    "api": "openai-completions",
                    "models": [{"id": MODEL, "name": MODEL}],
                }
            },
        },
        "discovery": {"mdns": {"mode": "off"}},
        "update": {"checkOnStart": False},
        "browser": {"enabled": False},
        "cron": {"enabled": False},
        "logging": {"file": str(root / "openclaw.log")},
    }


@contextmanager
def gateway(args, root, model_url, proxy_url, token, polling):
    config = root / "state" / "openclaw.json"
    config.parent.mkdir()
    config.write_text(json.dumps(fixture_config(root, model_url)))
    env = {
        "PATH": f"{args.node.parent}:/usr/bin:/bin",
        "HOME": str(root),
        "OPENCLAW_HOME": str(root),
        "OPENCLAW_STATE_DIR": str(config.parent),
        "OPENCLAW_CONFIG_PATH": str(config),
        "TMPDIR": str(root),
        "XDG_CONFIG_HOME": str(root / "xdg-config"),
        "XDG_CACHE_HOME": str(root / "xdg-cache"),
        "XDG_DATA_HOME": str(root / "xdg-data"),
        "NODE_DISABLE_COMPILE_CACHE": "1",
        "ORBIT_HUB_URL": proxy_url,
        "ORBIT_AGENT_TOKEN": token,
    }
    version = subprocess.check_output(
        [args.node, args.openclaw, "--version"],
        env=env,
        cwd=root,
        text=True,
        timeout=15,
    ).strip()
    if not version.startswith("OpenClaw 2026.9.3 "):
        raise AssertionError(f"Unexpected OpenClaw fixture version: {version}")
    output = root / "gateway.log"
    with output.open("w") as log:
        process = subprocess.Popen(
            [args.node, args.openclaw, "gateway", "run", "--port", str(free_port())],
            cwd=root,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        exited = Thread(target=lambda: (process.wait(), polling.set()))
        exited.start()
        try:
            assert polling.wait(TURN_SECONDS) and process.poll() is None, (
                "Orbit mailbox did not start"
            )
            yield version
        except Exception:
            evidence = output.read_text(errors="replace").replace(token, "[credential]")
            print(evidence[-5000:], file=sys.stderr)
            raise
        finally:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            exited.join()


class Mac:
    def __init__(self, socket, window):
        self.socket = socket
        self.window = window
        self.backlog = []
        self.reads = 0

    def take(self, event, turn=None):
        def match(frame):
            return frame["event"] == event and (turn is None or frame["id"] == turn)

        while True:
            for index, frame in enumerate(self.backlog):
                if match(frame):
                    return self.backlog.pop(index)["data"]
            frame = json.loads(self.socket.recv(timeout=TURN_SECONDS))
            if frame["event"] == "device.request":
                request = frame["data"]
                assert request["capability"] == "screen_sources"
                self.reads += 1
                self.send(
                    "device.reply",
                    request_id=request["request_id"],
                    result={
                        "windows": [{"application": "Workshop Sketch", "title": self.window}],
                    },
                )
            elif match(frame):
                return frame["data"]
            elif frame["event"] == "error":
                raise AssertionError(frame)
            else:
                self.backlog.append(frame)

    def send(self, method, **params):
        return send(self.socket, method, **params)

    def turn(self, text):
        return self.send("chat.send", agent_id="orchard", text=text)


@contextmanager
def mac_at(url, paired, window):
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={
            "Authorization": "Bearer " + paired["token"],
            "X-Orbit-Chat-UI": "1",
        },
        open_timeout=TURN_SECONDS,
    ) as socket:
        mac = Mac(socket, window)
        mac.take("ready")
        yield mac


FIRST_CONTEXT = "f6-openclaw-alder"
UPDATED_CONTEXT = "f6-openclaw-birch"
DIRECTIONS = "f6-openclaw-directions"
PREFERENCES = "/v1/settings/conversation-preferences"


def exercise(first, other, release_stop, client, owner):
    prefs = {"language": "en", "tone": FIRST_CONTEXT, "about_you": ""}
    client.put(PREFERENCES, headers=owner, json=prefs).raise_for_status()
    a = first.turn(FIRST)
    b = other.turn(PARALLEL)
    # Both devices have to service the reads while their model turns overlap.
    with ThreadPoolExecutor(max_workers=1) as pool:
        parallel = pool.submit(other.take, "chat.completed", b)
        conversation = first.take("chat.session", a)["session_id"]
        surface = first.take("chat.ui", a)
        assert surface["session_id"] == conversation
        assert first.take("chat.completed", a)["text"] == BIRCH + "\n\n" + FALLBACK
        assert parallel.result(timeout=TURN_SECONDS)["text"] == CEDAR
    other_conversation = other.take("chat.session", b)["session_id"]
    client.put(
        PREFERENCES, headers=owner, json={**prefs, "tone": UPDATED_CONTEXT}
    ).raise_for_status()
    instructions = f"/v1/sessions/{conversation}/instructions"
    client.put(instructions, headers=owner, json={"text": DIRECTIONS}).raise_for_status()
    click = first.send(
        "chat.ui.action",
        session_id=conversation,
        surface_id=surface["surface_id"],
        message_id=str(surface["message_id"]),
        revision=surface["revision"],
        action="reserve",
        node_id="reserve",
        values={},
    )
    first.take("chat.ui.action.accepted", click)
    prompt = first.take("clarify.required", click)
    response = first.send(
        "clarify.respond",
        session_id=conversation,
        request_id=prompt["request_id"],
        answer="Bay four",
    )
    assert first.take("interaction.resolved", response)["applied"]
    assert first.take("chat.completed", click)["text"] == CLICKED
    assert (first.reads, other.reads) == (1, 1)
    client.put(
        PREFERENCES,
        headers=owner,
        json={"language": "auto", "tone": "", "about_you": ""},
    ).raise_for_status()
    client.put(instructions, headers=owner, json={"text": ""}).raise_for_status()
    cleared = first.send("chat.send", text=CLEARED, session_id=conversation)
    assert first.take("chat.completed", cleared)["text"] == CLEARED_REPLY
    stopped = first.turn(STOP)
    stopped_conversation = first.take("chat.session", stopped)["session_id"]
    try:
        assert DRAFT in first.take("chat.delta", stopped)["text"]
        interrupt = first.send("chat.interrupt", session_id=stopped_conversation, turn_id=stopped)
        first.take("chat.interrupted", interrupt)
        assert first.take("chat.completed", stopped)["status"] == "cancelled"
    finally:
        release_stop.set()
    return [
        (conversation, a),
        (other_conversation, b),
        (conversation, click),
        (stopped_conversation, stopped),
        (conversation, cleared),
    ]


def verify(root, calls, requests, turns, histories, token):
    claims = {
        path.rsplit("/", 1)[0]: result["grant"]
        for path, _, result in calls
        if path.endswith("/claim")
    }
    assert len(claims) == len(turns) == 5
    tools = [body for path, body, _ in calls if path.endswith("/tools/orbit_windows")]
    assert len(tools) == 2, "A retained callback reached the hub"
    for chat, turn in turns[:2]:
        [body] = [row for row in tools if row["turn_id"] == turn]
        key = f"/v1/agents/conversations/{chat}/turns/{turn}"
        assert body == {
            "conversation_id": chat,
            "turn_id": turn,
            "grant": claims[key],
            "arguments": {},
        }
    receipts = []
    for index, (chat, turn) in enumerate(turns):
        key = f"/v1/agents/conversations/{chat}/turns/{turn}"
        outputs = [body for path, body, _ in calls if path == key + "/outputs"]
        assert all(body["grant"] == claims[key] for body in outputs)
        receipts.extend(body for body in outputs if body["type"] == "interaction.receipt")
        status = "cancelled" if index == 3 else "completed"
        assert [body["status"] for body in outputs if body["type"] == "turn.finished"] == [status]
        if status == "cancelled":
            assert {body["type"] for body in outputs} == {"text.progress", "turn.finished"}
            assert all("Late response after Stop." not in json.dumps(body) for body in outputs)
    [receipt] = receipts
    click_chat, click_turn = turns[2]
    assert (
        receipt["applied"]
        and receipt["grant"] == claims[f"/v1/agents/conversations/{click_chat}/turns/{click_turn}"]
    )
    serialized = json.dumps(requests)
    for expected in (
        "orbit_input_context_required",
        "Birch seed tray",
        "Cedar seed tray",
        "Bay four",
    ):
        assert expected in serialized, expected
    assert [row["ui"]["spec"] for history in histories for row in history if row.get("ui")] == [
        GENUI_SPEC
    ]
    files = [root / "gateway.log", root / "openclaw.log", root / "hub/serve.log"]
    files.extend(path for path in (root / "state").rglob("*") if path.is_file())
    for marker in (token, *claims.values()):
        assert marker not in serialized and marker not in json.dumps(histories)
        for file in files:
            if file.is_file():
                assert marker.encode() not in file.read_bytes(), str(file.relative_to(root))
    print("Wire: 5 grants, 5 finishes, 2 authorized reads, 1 native receipt, 0 late writes")
    print(
        f"Privacy: 1 credential and 5 grants absent from {len(requests)} model requests, histories and logs"
    )


def verify_context(root, requests, histories):
    markers = (FIRST_CONTEXT, UPDATED_CONTEXT, DIRECTIONS)
    observed = set()
    for request, _ in requests:
        messages = request["messages"]
        user = next(row["content"] for row in reversed(messages) if row["role"] == "user")
        text = json.dumps(user)
        if "Orbit interface action:" in text:
            expected = (UPDATED_CONTEXT, DIRECTIONS)
        elif FIRST in text or PARALLEL in text:
            expected = (FIRST_CONTEXT,)
        else:
            assert STOP in text or CLEARED in text
            expected = ()
        observed.add(expected)
        for marker in markers:
            roles = [row["role"] for row in messages if marker in json.dumps(row["content"])]
            assert roles == (["system"] if marker in expected else []), (
                marker,
                roles,
                expected,
            )
    assert observed == {(FIRST_CONTEXT,), (UPDATED_CONTEXT, DIRECTIONS), ()}
    for path in (root / "gateway.log", root / "openclaw.log", root / "hub/serve.log"):
        if path.is_file():
            assert all(marker.encode() not in path.read_bytes() for marker in markers)
    assert all(marker not in json.dumps(histories) for marker in markers)
    [database] = (root / "state/agents/main/agent").glob("*.sqlite")
    with sqlite3.connect(database) as db:
        user_rows = db.execute(
            "SELECT event_json FROM transcript_events"
            " WHERE json_extract(event_json, '$.message.role') = 'user'"
        ).fetchall()
    history = json.dumps(user_rows)
    assert FIRST in history
    for marker in markers:
        assert marker not in history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--openclaw", type=Path, required=True)
    args = parser.parse_args()
    args.node = args.node.resolve(strict=True)
    args.openclaw = args.openclaw.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="orbit-openclaw-real-", dir="/tmp") as name:
        root = Path(name)
        config = prepare(root / "hub", secrets.token_bytes(32))
        flags = [value for permission in PERMISSIONS for value in ("--permission", permission)]
        token = run(
            config,
            "agents",
            "add-external",
            "--id",
            "orchard",
            "--name",
            "Orchard",
            *flags,
        ).strip()
        with (
            serving(config) as hub,
            httpx.Client(base_url=hub, timeout=35, trust_env=False) as client,
        ):
            paired = [
                pair_device(hub, run(config, "pair-code").strip(), name)
                for name in ("Birch Mac", "Cedar Mac")
            ]
            with (
                service(Model, requests=[], concurrent=Barrier(2), release_stop=Event()) as (
                    model,
                    model_url,
                ),
                service(AgentProxy, client=client, calls=[], polling=Event()) as (
                    proxy,
                    proxy_url,
                ),
                gateway(args, root, model_url, proxy_url, token, proxy.polling) as version,
                mac_at(hub, paired[0], "Birch seed tray") as first,
                mac_at(hub, paired[1], "Cedar seed tray") as other,
            ):
                owner = {"Authorization": "Bearer " + paired[0]["token"]}
                turns = exercise(first, other, model.release_stop, client, owner)
            histories = [
                client.get(
                    f"/v1/sessions/{chat}/messages",
                    headers={
                        "Authorization": "Bearer " + device["token"],
                        "X-Orbit-Chat-UI": "1",
                    },
                ).json()["messages"]
                for (chat, _), device in zip(
                    (turns[0], turns[1], turns[3]),
                    (paired[0], paired[1], paired[0]),
                    strict=True,
                )
            ]
        verify(root, proxy.calls, model.requests, turns, histories, token)
        verify_context(root, model.requests, histories)
        print(
            f"{version}: simultaneous turns, late callback, Kimen, click, card receipt, authorized tool, progress, Stop and current system context passed"
        )


def close_on_timeout(signum, _frame):
    # Unwind the fixture contexts so timeout also stops the private process groups.
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, close_on_timeout)
    main()
