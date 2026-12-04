"""Install the Orbit platform against the contract kit's isolated hub."""

import asyncio
import importlib
import json
import os
import secrets
import time
from contextlib import contextmanager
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


@contextmanager
def serve_adapter_hub(tmp_path_factory):
    # A gateway can leave a five-second mailbox poll for the server to drain.
    # Share a listener across cases to pay that shutdown cost once per hub.
    config = prepare(tmp_path_factory.mktemp("hermes-adapters") / "hub", secrets.token_bytes(32))
    with serving(config) as url:
        yield config, url


@pytest.fixture(scope="module")
def adapter_hub(tmp_path_factory):
    with serve_adapter_hub(tmp_path_factory) as hub:
        yield hub


@pytest.fixture(scope="module")
def callback_hub(tmp_path_factory):
    # The ten callback cases each pair their own device. Give them a separate
    # hub so the other cases cannot spend their pairing attempts.
    with serve_adapter_hub(tmp_path_factory) as hub:
        yield hub


def adapter_device(hub, monkeypatch, *permissions):
    # Each case owns its mailbox, device, sessions and Hermes journal. A poll
    # still draining from a previous installation cannot occupy this one's slot.
    config, url = hub
    agent_id = secrets.token_hex(8)
    name = f"Birch Workshop {agent_id}"
    flags = [part for permission in permissions for part in ("--permission", permission)]
    token = run(config, "agents", "add-external", "--id", agent_id, "--name", name, *flags).strip()
    pair = run(config, "pair-code").strip()
    paired = pair_device(url, pair, name)
    monkeypatch.setenv("ORBIT_HUB_URL", url)
    monkeypatch.setenv("ORBIT_AGENT_TOKEN", token)
    return url, paired["token"], agent_id, name


@contextmanager
def mac_for_agent(url, device_token, agent_id):
    with connect(
        url.replace("http", "ws", 1) + "/v1/ws",
        additional_headers={"Authorization": f"Bearer {device_token}"},
        open_timeout=TURN_SECONDS,
    ) as mac:
        event = json.loads(mac.recv(timeout=TURN_SECONDS))
        assert event["event"] == "ready"
        # A running hub publishes changes made by the administrator CLI.
        deadline = time.monotonic() + TURN_SECONDS
        try:
            while not (
                event["event"] in {"ready", "agents.changed"}
                and any(agent["id"] == agent_id for agent in event["data"]["agents"])
            ):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                event = json.loads(mac.recv(timeout=remaining))
        except TimeoutError as exc:
            raise AssertionError(
                f"agent {agent_id} was not announced within {TURN_SECONDS} s"
            ) from exc
        yield mac


def test_orbit_platform_delivers_live_and_edited_final_text(hermes, adapter_hub, monkeypatch):
    url, device_token, agent_id, _ = adapter_device(adapter_hub, monkeypatch)
    adapter, _ = register_plugin()
    asyncio.run(text_exchange(adapter, url, device_token, agent_id))


async def text_exchange(adapter, url, device_token, agent_id):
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
    try:
        with mac_for_agent(url, device_token, agent_id) as mac:
            assert await adapter.connect()
            turn = send(mac, "chat.send", agent_id=agent_id, text="Find Ada Vale's workshop.")
            await asyncio.wait_for(entered.wait(), TURN_SECONDS)
            assert (await asyncio.to_thread(receive, mac, "chat.delta", turn))["text"] == "Bay"
            preview_seen.set()
            result = await asyncio.to_thread(receive, mac, "chat.completed", turn)
            assert result["text"] == "Bay four." and result["persisted"]
            empty = send(mac, "chat.send", agent_id=agent_id, text="No spoken answer")
            result = await asyncio.to_thread(receive, mac, "chat.completed", empty)
            assert result["status"] == "success" and result["text"] == ""
    finally:
        await adapter.disconnect()


def test_tool_callbacks_follow_the_exact_input(hermes, adapter_hub, monkeypatch):
    url, device_token, agent_id, name = adapter_device(
        adapter_hub, monkeypatch, "events:read", "messages:write", "tools:devices"
    )
    adapter, tools = register_plugin()
    asyncio.run(tool_exchange(adapter, tools, hermes, url, device_token, agent_id, name))


async def tool_exchange(adapter, tools, context, url, device_token, agent_id, device_name):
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
        assert not result.get("isError") and device_name in json.dumps(result)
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
    try:
        with mac_for_agent(url, device_token, agent_id) as mac:
            assert await adapter.connect()
            first = send(mac, "chat.send", agent_id=agent_id, text="First Birch turn")
            session = (await asyncio.to_thread(receive, mac, "chat.session", first))["session_id"]
            await asyncio.wait_for(first_started.wait(), TURN_SECONDS)
            parallel = send(mac, "chat.send", agent_id=agent_id, text="Parallel Cedar turn")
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


@pytest.mark.parametrize("input_context", ["closing", "other-chat"])
@pytest.mark.parametrize("callback", ["send", "edit-preview", "edit-final", "tool", "complete"])
def test_callbacks_require_a_live_attempt(
    hermes, callback_hub, monkeypatch, input_context, callback
):
    url, device_token, agent_id, _ = adapter_device(
        callback_hub, monkeypatch, "events:read", "messages:write", "tools:devices"
    )
    adapter, tools = register_plugin()
    asyncio.run(
        rejected_callback_exchange(
            adapter, tools, hermes, url, device_token, agent_id, input_context, callback
        )
    )


async def rejected_callback_exchange(
    adapter, tools, context, url, device_token, agent_id, input_context, callback
):
    callback_result = asyncio.get_running_loop().create_future()
    cedar_started, release_cedar = asyncio.Event(), asyncio.Event()
    cedar_chat = None
    birch_reply, cedar_reply = "Bay four is open.", "Bay six is open."
    received = []

    def record(response):
        request = response.request
        path = request.url.path
        if request.method == "POST" and path.endswith("/outputs"):
            body = json.loads(request.content)
            received.append((body["type"], body.get("text", body.get("status"))))
        elif request.method == "POST" and "/v1/agents/tools/" in path:
            received.append(("tool", path.rsplit("/", 1)[-1]))

    async def record_async(response):
        record(response)

    async def process(event):
        nonlocal cedar_chat
        chat = event.source.chat_id
        if event.text == "Cedar workshop":
            cedar_chat = chat
            cedar_started.set()
            await release_cedar.wait()
            await adapter.send(chat, cedar_reply, event.message_id, {"notify": True})
            await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
            return
        await adapter.send(chat, birch_reply, event.message_id, {"notify": True})
        if input_context == "closing":
            # The close waits for this processing task, so the input remains indexed.
            await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
        else:
            assert cedar_chat is not None and cedar_chat != chat
            chat = cedar_chat
        cause = await invoke_callback(adapter, tools, context, callback, chat, event.message_id)
        if input_context == "other-chat":
            await adapter.on_processing_complete(event, ProcessingOutcome.SUCCESS)
        callback_result.set_result(cause)

    adapter.process = process
    try:
        with mac_for_agent(url, device_token, agent_id) as mac:
            assert await adapter.connect()
            if input_context == "other-chat":
                cedar = send(mac, "chat.send", agent_id=agent_id, text="Cedar workshop")
                await asyncio.wait_for(cedar_started.wait(), TURN_SECONDS)
            adapter.hub.polling.event_hooks["response"].append(record_async)
            adapter.hub.tools.event_hooks["response"].append(record)
            birch = send(mac, "chat.send", agent_id=agent_id, text="Birch workshop")
            cause = await asyncio.wait_for(callback_result, TURN_SECONDS)
            await asyncio.wait_for(asyncio.gather(*adapter.closing), TURN_SECONDS)
            if callback != "complete":
                assert cause == "orbit_input_context_required"
            birch_outputs = [("message", birch_reply), ("turn.finished", "completed")]
            assert received == birch_outputs
            result = await asyncio.to_thread(receive, mac, "chat.completed", birch)
            assert result["status"] == "success" and result["text"] == birch_reply
            if input_context == "other-chat":
                release_cedar.set()
                result = await asyncio.to_thread(receive, mac, "chat.completed", cedar)
                await asyncio.wait_for(asyncio.gather(*adapter.closing), TURN_SECONDS)
                assert result["status"] == "success" and result["text"] == cedar_reply
                assert received == birch_outputs + [
                    ("message", cedar_reply),
                    ("turn.finished", "completed"),
                ]
    finally:
        await adapter.disconnect()


async def invoke_callback(adapter, tools, context, callback, chat, event_id):
    if callback == "complete":
        event = SimpleNamespace(source=SimpleNamespace(chat_id=chat), message_id=event_id)
        await adapter.on_processing_complete(event, ProcessingOutcome.FAILURE)
        return
    if callback == "tool":
        context.set(
            {
                "HERMES_SESSION_PLATFORM": "orbit",
                "HERMES_SESSION_ID": chat,
                "HERMES_SESSION_CHAT_ID": chat,
                "HERMES_SESSION_MESSAGE_ID": event_id,
            }
        )
        reply = await asyncio.to_thread(tools["orbit_devices"], {}, session_id=chat)
        return json.loads(reply).get("error")
    if callback == "send":
        result = await adapter.send(chat, "Use bay nine.", event_id, {"notify": True})
    else:
        result = await adapter.edit_message(
            chat, event_id, "Use bay nine.", finalize=callback == "edit-final"
        )
    return getattr(result, "error", None)


def test_restarted_adapter_settles_a_claim_without_running_it_again(
    hermes, adapter_hub, monkeypatch
):
    url, device_token, agent_id, _ = adapter_device(adapter_hub, monkeypatch)
    old, _ = register_plugin()
    new, _ = register_plugin()
    asyncio.run(restart_exchange(old, new, url, device_token, agent_id))


async def restart_exchange(old, new, url, device_token, agent_id):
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
    with mac_for_agent(url, device_token, agent_id) as mac:
        assert await old.connect()
        turn = send(mac, "chat.send", agent_id=agent_id, text="Lost before answering")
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
            follow_up = send(mac, "chat.send", agent_id=agent_id, text="After restart")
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


def test_plugin_passes_orbit_context_as_system_context(hermes):
    adapter, _ = register_plugin()
    event = {
        "event_id": "input",
        "conversation_id": "birch",
        "turn_id": "first",
        "type": "ui.action",
        "data": {"action": "open", "values": {}},
        "orbit_context": {"version": 1, "system_prompt": "f6-birch-system"},
    }

    async def exercise():
        captured = []

        async def receive(ingress):
            captured.append(ingress)

        async def claim(_attempt):
            return True

        adapter.handle_message = receive
        adapter.claim = claim
        adapter.journal = SimpleNamespace(
            prepare=lambda *_: ("claim", False), started=lambda _: None
        )
        await adapter.submit(event)
        [ingress] = captured
        assert getattr(ingress, "channel_prompt", None) == "f6-birch-system"
        assert "f6-birch-system" not in ingress.text

    asyncio.run(exercise())
