"""Install the Orbit platform against the contract kit's isolated hub."""

import asyncio
import importlib
import json
import os
import secrets
from contextvars import ContextVar
from enum import Enum
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from kit_hub import TURN_SECONDS, pair_device, prepare, run, serving
from test_external_agent import receive, send
from websockets.sync.client import connect

PACKAGE = Path(__file__).resolve().parents[2] / "integrations" / "hermes"


class ProcessingOutcome(Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"


class BaseAdapter:
    """The gateway starts one task per input and reports completion separately."""

    def __init__(self, _config, platform):
        self.platform = platform
        self.tasks = set()

    def _mark_connected(self):
        pass

    def _mark_disconnected(self):
        pass

    def build_source(self, **fields):
        return SimpleNamespace(**fields)

    async def handle_message(self, event):
        task = asyncio.create_task(self.process(event))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.remove)

    async def cancel_background_tasks(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


@pytest.fixture
def hermes(monkeypatch, tmp_path):
    import sys

    context = ContextVar("fixture_session", default=None)
    modules = {
        "gateway": {},
        "gateway.config": {"Platform": str},
        "gateway.platforms": {},
        "gateway.platforms.base": {
            "BasePlatformAdapter": BaseAdapter,
            "MessageEvent": SimpleNamespace,
            "SendResult": SimpleNamespace,
            "ProcessingOutcome": ProcessingOutcome,
        },
        "gateway.platforms._shared": {"get_scoped_secret": os.environ.get},
        "gateway.session_context": {
            "bound_session_key": lambda: (context.get() or {}).get("HERMES_SESSION_CHAT_ID", ""),
            "get_session_env": lambda key: (context.get() or {}).get(key, ""),
        },
        "hermes_constants": {"get_hermes_home": lambda: tmp_path},
    }
    for name, members in modules.items():
        module = ModuleType(name)
        module.__dict__.update(members)
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.syspath_prepend(str(PACKAGE))
    yield context
    for name in tuple(sys.modules):
        if name == "orbit" or name.startswith("orbit."):
            del sys.modules[name]


def register_plugin():
    assert (PACKAGE / "orbit" / "plugin.yaml").is_file(), "Hermes has no Orbit platform to install"
    adapters, tools = {}, {}
    ctx = SimpleNamespace(
        register_platform=lambda **entry: adapters.update(
            {entry["name"]: entry["adapter_factory"]}
        ),
        register_tool=lambda **tool: tools.update({tool["name"]: tool["handler"]}),
    )
    importlib.import_module("orbit").register(ctx)
    assert "orbit" in adapters
    return adapters["orbit"](SimpleNamespace(extra={})), tools


def test_orbit_platform_delivers_live_and_edited_final_text(hermes, tmp_path, monkeypatch):
    config = prepare(tmp_path / "hub", secrets.token_bytes(32))
    pair = run(config, "pair-code").strip()
    token = run(config, "agents", "add-external", "--id", "birch", "--name", "Birch").strip()
    with serving(config) as url:
        paired = pair_device(url, pair, "Birch Workshop Mac")
        monkeypatch.setenv("ORBIT_HUB_URL", url)
        monkeypatch.setenv("ORBIT_AGENT_TOKEN", token)
        adapter, _ = register_plugin()
        asyncio.run(text_exchange(adapter, url, paired["token"]))


async def text_exchange(adapter, url, device_token):
    preview_seen = asyncio.Event()
    entered = asyncio.Event()

    async def process(event):
        if event.text == "No spoken answer":
            await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
            return
        entered.set()
        chat = event.source.chat_id
        response = await adapter.send(
            chat, "Bay", reply_to=event.message_id, metadata={"expect_edits": True}
        )
        assert response.success
        await preview_seen.wait()
        edit = await adapter.edit_message(chat, response.message_id, "Bay four.", finalize=True)
        assert edit.success
        await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)

    adapter.process = process
    headers = {"Authorization": f"Bearer {device_token}"}
    assert await adapter.connect()
    try:
        with connect(
            url.replace("http", "ws", 1) + "/v1/ws",
            additional_headers=headers,
            open_timeout=TURN_SECONDS,
        ) as mac:
            assert json.loads(mac.recv(timeout=TURN_SECONDS))["event"] == "ready"
            turn = send(mac, "chat.send", agent_id="birch", text="Find Ada Vale's workshop.")
            await asyncio.wait_for(entered.wait(), TURN_SECONDS)
            assert (await asyncio.to_thread(receive, mac, "chat.delta", turn))["text"] == "Bay"
            preview_seen.set()
            result = await asyncio.to_thread(receive, mac, "chat.completed", turn)
            assert result["text"] == "Bay four." and result["persisted"]
            empty = send(mac, "chat.send", agent_id="birch", text="No spoken answer")
            result = await asyncio.to_thread(receive, mac, "chat.completed", empty)
            assert result["status"] == "success" and result["text"] == ""
    finally:
        await adapter.disconnect()


def test_tool_callbacks_follow_the_exact_input(hermes, tmp_path, monkeypatch):
    config = prepare(tmp_path / "hub", secrets.token_bytes(32))
    pair = run(config, "pair-code").strip()
    argv = ["agents", "add-external", "--id", "birch", "--name", "Birch"]
    for permission in ("events:read", "messages:write", "tools:devices"):
        argv.extend(("--permission", permission))
    token = run(config, *argv).strip()
    with serving(config) as url:
        paired = pair_device(url, pair, "Birch Workshop Mac")
        monkeypatch.setenv("ORBIT_HUB_URL", url)
        monkeypatch.setenv("ORBIT_AGENT_TOKEN", token)
        adapter, tools = register_plugin()
        asyncio.run(tool_exchange(adapter, tools, hermes, url, paired["token"]))


async def tool_exchange(adapter, tools, context, url, device_token):
    from contextvars import copy_context

    first_started, second_started = asyncio.Event(), asyncio.Event()
    release_second = asyncio.Event()
    old_callback = None

    async def process(event):
        nonlocal old_callback
        chat = event.source.chat_id
        context.set(
            {
                "HERMES_SESSION_PLATFORM": "orbit",
                "HERMES_SESSION_ID": chat,
                "HERMES_SESSION_CHAT_ID": chat,
                "HERMES_SESSION_MESSAGE_ID": event.message_id,
            }
        )
        invoke = tools["orbit_devices"]
        result = json.loads(await asyncio.to_thread(invoke, {}, session_id=chat))
        assert not result.get("isError") and "Birch Workshop Mac" in json.dumps(result)
        if event.text == "First Birch turn":
            old_callback = copy_context()
            first_started.set()
            await second_started.wait()
        elif event.text == "Parallel Cedar turn":
            second_started.set()
            await release_second.wait()
        else:
            assert old_callback is not None
            late = await asyncio.to_thread(old_callback.run, invoke, {}, session_id=chat)
            assert json.loads(late)["error"] == "orbit_input_context_required"
            missing = await asyncio.to_thread(invoke, {}, session_id="another-session")
            assert json.loads(missing)["error"] == "orbit_input_context_required"
        await adapter.send(chat, event.text + " answered", event.message_id, {"notify": True})
        await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)

    adapter.process = process
    assert await adapter.connect()
    try:
        with connect(
            url.replace("http", "ws", 1) + "/v1/ws",
            additional_headers={"Authorization": f"Bearer {device_token}"},
            open_timeout=TURN_SECONDS,
        ) as mac:
            assert json.loads(mac.recv(timeout=TURN_SECONDS))["event"] == "ready"
            first = send(mac, "chat.send", agent_id="birch", text="First Birch turn")
            session = (await asyncio.to_thread(receive, mac, "chat.session", first))["session_id"]
            await asyncio.wait_for(first_started.wait(), TURN_SECONDS)
            parallel = send(mac, "chat.send", agent_id="birch", text="Parallel Cedar turn")
            assert (await asyncio.to_thread(receive, mac, "chat.completed", first))["text"] == (
                "First Birch turn answered"
            )
            later = send(mac, "chat.send", session_id=session, text="Second Birch turn")
            assert (await asyncio.to_thread(receive, mac, "chat.completed", later))["text"] == (
                "Second Birch turn answered"
            )
            release_second.set()
            assert (await asyncio.to_thread(receive, mac, "chat.completed", parallel))["text"] == (
                "Parallel Cedar turn answered"
            )
    finally:
        await adapter.disconnect()


def test_restarted_adapter_settles_a_claim_without_running_it_again(hermes, tmp_path, monkeypatch):
    config = prepare(tmp_path / "hub", secrets.token_bytes(32))
    pair = run(config, "pair-code").strip()
    token = run(config, "agents", "add-external", "--id", "birch", "--name", "Birch").strip()
    with serving(config) as url:
        paired = pair_device(url, pair, "Birch Workshop Mac")
        monkeypatch.setenv("ORBIT_HUB_URL", url)
        monkeypatch.setenv("ORBIT_AGENT_TOKEN", token)
        old, _ = register_plugin()
        new, _ = register_plugin()
        asyncio.run(restart_exchange(old, new, url, paired["token"]))


async def restart_exchange(old, new, url, device_token):
    entered = asyncio.Event()
    incoming = []

    async def lost(event):
        incoming.append(event.source.chat_id)
        entered.set()
        await asyncio.Future()

    async def recovered(event):
        assert event.text == "After restart"
        assert len(incoming) == 1 and incoming[0] != event.source.chat_id
        await new.on_processing_complete(event, ProcessingOutcome.SUCCESS)

    old.process, new.process = lost, recovered
    assert await old.connect()
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={"Authorization": f"Bearer {device_token}"},
        open_timeout=TURN_SECONDS,
    ) as mac:
        assert json.loads(mac.recv(timeout=TURN_SECONDS))["event"] == "ready"
        turn = send(mac, "chat.send", agent_id="birch", text="Lost before answering")
        session = (await asyncio.to_thread(receive, mac, "chat.session", turn))["session_id"]
        try:
            await asyncio.wait_for(entered.wait(), TURN_SECONDS)
        finally:
            await old.disconnect()
        assert await new.connect()
        try:
            unknown = await asyncio.to_thread(refused_turn, mac, turn)
            assert unknown["refusal"]["cause"] == "hermes_execution_interrupted"
            same_chat = send(mac, "chat.send", session_id=session, text="The same conversation")
            refusal = await asyncio.to_thread(refused_turn, mac, same_chat)
            assert refusal["code"] == "turn_outcome_unknown"
            follow_up = send(mac, "chat.send", agent_id="birch", text="After restart")
            result = await asyncio.to_thread(receive, mac, "chat.completed", follow_up)
            assert result["status"] == "success"
        finally:
            await new.disconnect()


def refused_turn(mac, turn):
    while True:
        frame = json.loads(mac.recv(timeout=TURN_SECONDS))
        if frame["id"] == turn and frame["event"] in {"error", "chat.completed"}:
            assert frame["event"] == "error"
            return frame["data"]
