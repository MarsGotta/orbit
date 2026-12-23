"""A conversation lives in the hub: any paired Mac of the person carries it on.

The hub keeps one owner per conversation and each Mac's runtime holds what is
live of its own. A `chat.send` from another Mac moves the conversation to the
Mac that writes, unless a turn is under way there; the previous owner lets go
of what it held and the new one reopens the agent's session the way a hub
restart does. Every Mac, person and conversation here is invented.
"""

# ruff: noqa: F811

import asyncio
from uuid import uuid4

import pytest
from conftest import device, only, said
from support_app import client
from test_agent_access import bridged_agents, post, signed_attachment_read  # noqa: F401
from test_session_resume import ResumableAdapter, ResumableConnection

from orbit_hub.assistant import handover
from orbit_hub.errors import render
from orbit_hub.protocol import HubError, InterruptParams, SendParams, SessionParams
from orbit_hub.runtime import Runtimes, TurnInputTracker

MAC_A = "Mac de prueba A"
MAC_B = "Mac de prueba B"


class HoldingConnection(ResumableConnection):
    """A Hermes that, while `adapter.hold` is set, takes a prompt and keeps
    answering it until the test finishes it."""

    async def rpc(self, method, params):
        if method == "prompt.submit" and self.adapter.hold:
            self.calls.append((method, params))
            return {"status": "streaming"}
        return await super().rpc(method, params)


class HoldingAdapter(ResumableAdapter):
    def __init__(self):
        super().__init__()
        self.hold = False

    def connection(self, device, device_name, callback):
        connection = HoldingConnection(
            callback, self.stored_sessions, f"synthetic-epoch-{len(self.connections)}", self
        )
        self.connections.append(connection)
        return connection


def macs(store, adapter):
    """Two paired Macs of one person and the hub's runtimes for them."""
    first = device(store, MAC_A)["device_id"]
    second = device(store, MAC_B)["device_id"]
    runtimes = Runtimes(store, only(adapter), lambda: 1001, None, TurnInputTracker(lambda: 1001))
    return runtimes, first, second


async def sent(runtime, text, session_id=None):
    _, result = await runtime.handle(
        "chat.send", SendParams(text=text, session_id=session_id), str(uuid4())
    )
    return result["session_id"]


def frames(queue):
    seen = []
    while not queue.empty():
        seen.append(queue.get_nowait())
    return seen


async def test_a_conversation_started_on_one_mac_continues_on_another_and_back(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Planifica la visita al vivero Brezo")
    watching = b.subscribe()

    assert await sent(b, "Añade la compra de semillas", session) == session

    row = store.chat.session(None, session)
    assert (row["device_id"], row["status"]) == (second, "completed")
    history = said(store, None, session)
    assert [message["role"] for message in history] == ["user", "assistant"] * 2
    assert history[2]["text"] == "Añade la compra de semillas"
    completed = [frame for frame in frames(watching) if frame["event"] == "chat.completed"]
    assert [frame["data"]["session_id"] for frame in completed] == [session]
    # The Mac that writes reopens the agent's session, as after a restart.
    assert adapter.connections[1].calls[0][0] == "session.resume"
    # The Mac it came from let go of what it held live, without closing it.
    assert session not in a.bindings.values()
    assert session not in a.turn_ids
    assert adapter.connections[0].connected

    assert await sent(a, "¿Y el riego de la semana?", session) == session
    assert store.chat.session(None, session)["device_id"] == first
    assert len(said(store, None, session)) == 6
    assert session not in b.bindings.values()


async def test_a_revoked_macs_conversation_continues_on_another(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    session = await sent(runtimes.of(first), "Resume la reunión con Huerta Norte")
    store.devices.revoke(first)

    assert await sent(runtimes.of(second), "Y prepara el correo", session) == session

    assert store.chat.session(None, session)["device_id"] == second
    assert said(store, None, session)[-1]["text"] == "respuesta sintética"


async def test_a_turn_under_way_keeps_the_conversation_and_names_its_mac(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Hola")
    adapter.hold = True
    await a.handle("chat.send", SendParams(text="Redacta el informe", session_id=session), "t1")

    with pytest.raises(HubError) as refused:
        await sent(b, "Otra cosa", session)

    assert refused.value.code == "session_busy"
    assert refused.value.numbers["device_name"] == MAC_A
    wire = render(refused.value.code, refused.value.message, numbers=refused.value.numbers)
    assert wire["refusal"]["device_name"] == MAC_A
    # Refused before anything reached the agent from the Mac that wrote.
    assert len(adapter.connections) == 1
    upstream = store.chat.session(first, session)["runtime_id"]
    await a.connections["default"].receive(
        {
            "type": "message.complete",
            "session_id": upstream,
            "payload": {"text": "Informe listo", "status": "success"},
        }
    )
    assert store.chat.session(first, session)["status"] == "completed"
    assert said(store, first, session)[-1]["text"] == "Informe listo"


async def test_a_send_its_mac_is_still_admitting_keeps_the_conversation(environment):
    """A's send is opening its agent's connection, its turn not committed yet:
    B's send is refused with A's name, and A's send then goes through."""
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Hola")
    opening, release = asyncio.Event(), asyncio.Event()
    connect = a.connect

    async def slow_connect(agent_id):
        opening.set()
        await release.wait()
        return await connect(agent_id)

    a.connect = slow_connect
    admitting = asyncio.create_task(sent(a, "Sigue tú", session))
    await opening.wait()

    with pytest.raises(HubError) as refused:
        await sent(b, "Mejor yo", session)

    assert refused.value.code == "session_busy"
    assert refused.value.numbers["device_name"] == MAC_A
    release.set()
    assert await admitting == session
    assert store.chat.session(None, session)["device_id"] == first
    assert said(store, None, session)[-2]["text"] == "Sigue tú"


async def test_a_turn_its_revoked_mac_left_open_does_not_hold_the_conversation(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Hola")
    adapter.hold = True
    await a.handle("chat.send", SendParams(text="Redacta el informe", session_id=session), "t1")
    store.devices.revoke(first)
    await a.revoke()
    adapter.hold = False
    watching = b.subscribe()

    assert await sent(b, "Sigue con el informe", session) == session

    warnings = [
        frame["data"]["text"]
        for frame in frames(watching)
        if frame["event"] == "chat.status" and frame["data"]["kind"] == "warning"
    ]
    assert any("cut and the Mac that sent it was revoked" in text for text in warnings), warnings


async def test_a_handover_and_the_instructions_of_another_macs_conversation(environment):
    _, store, _ = environment
    owner, reader = device(store, MAC_A), device(store, MAC_B)
    session = store.chat.create_session(
        owner["device_id"], "default", "live", "stored", "epoch", 1000.0
    )
    store.chat.append_message(session, "user", "¿Cuánto abono para el huerto?", now_ms=1)
    path = f"/v1/sessions/{session}/instructions"
    reading = {"Authorization": f"Bearer {reader['token']}"}
    with client(environment) as http:
        written = http.put(path, headers=reading, json={"text": "Responde en metros"})
        assert written.status_code == 200, written.text
        assert http.get(path, headers=reading).json()["text"] == "Responde en metros"
        missing = http.get(f"/v1/sessions/{uuid4()}/instructions", headers=reading)
        assert missing.json()["code"] == "session_not_found"
        with http.websocket_connect("wss://localhost/v1/ws", headers=reading) as mac:
            turn = str(uuid4())
            params = {"text": "", "agent_id": "default", "handover_from": session}
            mac.send_json({"v": 1, "id": turn, "method": "chat.send", "params": params})
            opened = next_frame(mac, "chat.session", turn)
    assert handover.origin(store, opened["session_id"]) == {
        "session_id": session,
        "agent_id": "default",
    }
    assert store.chat.session(None, opened["session_id"])["device_id"] == reader["device_id"]
    assert store.chat.session(None, session)["device_id"] == owner["device_id"]


def next_frame(mac, event, turn, *, field=None):
    """The first `event` of `turn`, with `field` when one is named."""
    while True:
        frame = mac.receive_json()
        assert frame["event"] != "error", frame
        if frame["event"] == event and frame["id"] == turn and field in (None, *frame["data"]):
            return frame["data"]


async def test_turn_controls_stay_with_the_mac_of_the_turn(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Hola")
    adapter.hold = True
    turn = str(uuid4())
    await a.handle("chat.send", SendParams(text="Redacta el informe", session_id=session), turn)

    with pytest.raises(HubError) as refused:
        await b.handle(
            "chat.interrupt", InterruptParams(session_id=session, turn_id=turn), str(uuid4())
        )

    assert refused.value.code == "session_not_found"
    assert store.chat.session(first, session)["status"] == "streaming"


async def test_another_mac_observes_the_conversation_and_its_live_turn(environment):
    _, store, _ = environment
    adapter = HoldingAdapter()
    runtimes, first, second = macs(store, adapter)
    a, b = runtimes.of(first), runtimes.of(second)
    session = await sent(a, "Hola")
    adapter.hold = True
    turn = str(uuid4())
    await a.handle("chat.send", SendParams(text="Redacta el informe", session_id=session), turn)

    _, snapshot = await b.handle("chat.observe", SessionParams(session_id=session), str(uuid4()))

    [observed] = snapshot["sessions"]
    assert (observed["session_id"], observed["turn_id"]) == (session, turn)
    assert observed["status"] == "streaming"
    assert observed["turn"]["user"]["text"] == "Redacta el informe"
    with pytest.raises(HubError) as missing:
        await b.handle("chat.observe", SessionParams(session_id=str(uuid4())), str(uuid4()))
    assert missing.value.code == "session_not_found"


def test_a_resent_message_after_the_conversation_moved_is_kept_once(environment):
    settings, store, _ = environment
    owner, writer = device(store, MAC_A), device(store, MAC_B)
    with client((settings, store, HoldingAdapter())) as http:
        with http.websocket_connect(
            "wss://localhost/v1/ws", headers={"Authorization": f"Bearer {owner['token']}"}
        ) as mac:
            turn = str(uuid4())
            mac.send_json(
                {"v": 1, "id": turn, "method": "chat.send", "params": {"text": "Primera"}}
            )
            session = next_frame(mac, "chat.session", turn)["session_id"]
            next_frame(mac, "chat.completed", turn)
        with http.websocket_connect(
            "wss://localhost/v1/ws", headers={"Authorization": f"Bearer {writer['token']}"}
        ) as mac:
            frame = {
                "v": 1,
                "id": str(uuid4()),
                "method": "chat.send",
                "params": {"text": "Segunda", "session_id": session, "client_id": "nota-7"},
            }
            mac.send_json(frame)
            # The send's own reply, after its turn: its receipt is kept by then.
            reply = next_frame(mac, "chat.session", frame["id"], field="status")
            mac.send_json(frame)
            again = next_frame(mac, "chat.session", frame["id"], field="status")
    assert again == reply
    texts = [message["text"] for message in said(store, None, session)]
    assert texts.count("Segunda") == 1
    assert store.chat.session(None, session)["device_id"] == writer["device_id"]


async def test_a_file_sent_from_one_mac_is_read_in_a_turn_of_another(bridged_agents):
    """orbit_attachment asks with the Mac of the turn: a file attached from
    the Mac that wrote before is still the conversation's."""
    app, store = bridged_agents
    sender, follower = device(store, MAC_A), device(store, MAC_B)
    attachment = store.attachments.put(sender["device_id"], "lista.txt", b"Semillas y abono.\n", 1)
    session = store.chat.create_session(sender["device_id"], "vega", "rt", "st", "ep", 1.0)
    store.chat.append_message(session, "user", "Mira", now_ms=1, attachments=[attachment["id"]])
    store.chat.move(session, follower["device_id"], store.chat.session(None, session), "idle")

    read = await post(app, signed_attachment_read(follower, attachment["id"], "vega"))

    assert read.status_code == 200, read.text
    assert read.json()["text"] == "Semillas y abono.\n"
