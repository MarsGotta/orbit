"""Which Mac each step used, and which Macs there are.

A step of an Orbit tool that reaches a Mac names that Mac (`chat.item.device`):
the one its call names, or else the Mac of the turn. The summary kept with
the answer lists the Macs the turn used (`work.devices`). Every connected
Mac hears of the person's Macs right after `ready` and whenever one
connects, disconnects, pairs or is revoked (the `devices` event). Every Mac
here is invented.
"""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from conftest import device
from support_app import client
from test_conversation_across_macs import MAC_A, MAC_B, HoldingAdapter, macs, sent

from orbit_hub.assistant.backend import ActivityItem
from orbit_hub.protocol import SendParams

# How long a frame the hub sends at once may take to arrive. It decides only
# a red run, where the frame never comes; a green one returns on arrival.
ARRIVAL_SECONDS = 10


def step(upstream, item_id, tool, arguments, phase="completed"):
    return ActivityItem(upstream, item_id, "tool", phase, tool=tool, arguments=arguments)


async def test_each_step_names_its_mac_and_the_answer_keeps_them(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    b.subscribe()
    session = await sent(a, "Hola")
    adapter.hold = True
    turn = str(uuid4())
    await a.handle("chat.send", SendParams(text="Mira los dos Macs", session_id=session), turn)
    seen = a.subscribe()
    upstream = store.chat.session(first, session)["runtime_id"]
    for event in (
        step(upstream, "c1", "mcp__orbit__orbit_look", {}),
        step(upstream, "c2", "mcp__orbit__orbit_windows", {"device": "mac de prueba b"}),
        step(upstream, "c3", "mcp__orbit__orbit_files_list", {"device": "Mac inventado"}),
        step(upstream, "c4", "mcp__orbit__orbit_meetings", {}),
        step(upstream, "c5", "mcp__orbit__orbit_look", {}),
    ):
        await a.on_event("default", event)

    items = {}
    while not seen.empty():
        frame = seen.get_nowait()
        if frame["event"] == "chat.item":
            items[frame["data"]["item_id"]] = frame["data"]
    assert items["c1"]["device"] == {"id": first, "name": MAC_A}
    assert items["c2"]["device"] == {"id": second, "name": MAC_B}
    # A Mac the hub does not have, and a read of the hub, name no Mac.
    assert "device" not in items["c3"] and "device" not in items["c4"]
    await a.connections["default"].receive(
        {
            "type": "message.complete",
            "session_id": upstream,
            "payload": {"text": "Hecho", "status": "success"},
        }
    )
    [answer] = [
        message
        for message in store.chat.session_messages(None, session, None, 10)["messages"]
        if message["text"] == "Hecho"
    ]
    assert answer["work"]["devices"] == [
        {"id": first, "name": MAC_A},
        {"id": second, "name": MAC_B},
    ]


async def test_a_turn_that_used_no_mac_keeps_no_devices(environment):
    _, store, _ = environment
    runtimes, first, _ = macs(store, HoldingAdapter())
    session = await sent(runtimes.of(first), "Hola")
    [answer] = [
        message
        for message in store.chat.session_messages(None, session, None, 10)["messages"]
        if message["role"] == "assistant"
    ]
    assert "devices" not in answer.get("work", {})


def headers(paired):
    return {"Authorization": f"Bearer {paired['token']}"}


def listed(frame):
    return {row["name"]: row["connected"] for row in frame["data"]["devices"]}


def next_devices(mac, wanted):
    """The next `devices` event whose listing is `wanted` ({name: connected})."""
    while True:
        frame = mac.receive_json()
        if frame["event"] == "devices" and listed(frame) == wanted:
            return frame


def arrives(waiting, mac, wanted):
    return waiting.submit(next_devices, mac, wanted).result(timeout=ARRIVAL_SECONDS)


def received(waiting, mac):
    """The next frame the hub has already sent."""
    return waiting.submit(mac.receive_json).result(timeout=ARRIVAL_SECONDS)


def test_every_mac_hears_which_macs_are_connected(environment):
    _, store, _ = environment
    first, second = device(store, MAC_A), device(store, MAC_B)
    absent = device(store, "Mac de prueba C")
    with (
        client(environment) as http,
        ThreadPoolExecutor() as waiting,
        http.websocket_connect("wss://localhost/v1/ws", headers=headers(first)) as a,
    ):
        assert a.receive_json()["event"] == "ready"
        right_after = received(waiting, a)
        assert right_after["event"] == "devices" and right_after["id"] is None
        assert listed(right_after) == {MAC_A: True, MAC_B: False, "Mac de prueba C": False}
        assert all(isinstance(row["last_seen_ms"], int) for row in right_after["data"]["devices"])
        assert "omitted" not in right_after["data"]
        with http.websocket_connect("wss://localhost/v1/ws", headers=headers(second)) as b:
            assert b.receive_json()["event"] == "ready"
            assert listed(received(waiting, b))[MAC_B] is True
            arrives(waiting, a, {MAC_A: True, MAC_B: True, "Mac de prueba C": False})
        arrives(waiting, a, {MAC_A: True, MAC_B: False, "Mac de prueba C": False})
        store.devices.revoke(absent["device_id"])
        arrives(waiting, a, {MAC_A: True, MAC_B: False})
        code = store.devices.create_code(1000)
        assert http.post("/v1/pair", json={"code": code, "name": "Mac de prueba D"}).is_success
        arrives(waiting, a, {MAC_A: True, MAC_B: False, "Mac de prueba D": False})


def test_the_event_lists_at_most_its_ceiling_and_counts_the_rest(environment):
    from orbit_hub.runtime.macs import DEVICES_EVENT_LIMIT, devices_event

    _, store, _ = environment
    for index in range(DEVICES_EVENT_LIMIT + 2):
        device(store, f"Mac de prueba {index:02d}")
    frame = devices_event(store, {})
    assert len(frame["data"]["devices"]) == DEVICES_EVENT_LIMIT == 64
    assert frame["data"]["omitted"] == 2


async def test_the_revocation_pass_tells_the_macs_only_when_a_device_is_revoked(
    environment, monkeypatch
):
    """The hub's once-a-second pass says nothing while nothing changes."""
    from orbit_hub import background
    from orbit_hub.runtime import macs as registry

    _, store, _ = environment
    device(store, MAC_A)
    spare = device(store, MAC_B)["device_id"]
    announced = []
    monkeypatch.setattr(registry, "announce", lambda *_args, **_kwargs: announced.append(1))
    passes = []

    class Done(Exception):
        pass

    async def after_each_pass(_seconds):
        passes.append(len(announced))
        if len(passes) == 2:
            store.devices.revoke(spare)
        if len(passes) == 4:
            raise Done

    monkeypatch.setattr(background.asyncio, "sleep", after_each_pass)
    with pytest.raises(Done):
        await background.enforce_revocations({}, store)

    # Nothing on the first two passes; once on the pass after the revocation.
    assert passes == [0, 0, 1, 1]
