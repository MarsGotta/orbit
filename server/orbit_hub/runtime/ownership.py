"""A conversation another Mac carries on becomes that Mac's.

The conversation lives in the hub, and every paired Mac of the person can
follow it: the agent runs on the hub or its own server, never on the Mac,
which only lends its tools. The hub keeps one owner per conversation
(`sessions.device_id`), and each Mac's runtime holds what is live of its own:
the agent's session there, the turn in flight and its questions.

A `chat.send` from another Mac moves the owner to the Mac that writes, in one
transaction, unless a turn is under way: then it is refused with the Mac that
has it (`session_busy`, `device_name`), and that turn goes on. The previous
owner's runtime lets go of what it held of the conversation without closing
the agent's session, and the new owner reopens it the way a hub restart does
(`resume`). A revoked Mac never writes, but its conversations move like any
other: that is how a person carries on after formatting a Mac.

Only the conversation moves. Its turn's controls (interrupt, an approval, a
clarification) stay with the Mac of the turn, which is the owner while one is
under way.

The previous owner's connection stays attached to the agent's session, and
an agent that asks every attached connection (Hermes) asks it too: there the
question is left to the Mac that has the conversation (`held_elsewhere`),
never refused, because the agent takes the first answer from any of them.
When that Mac can no longer answer (its connection to the agent is lost, or
it is revoked), what was left to it is refused with its cause
(`release_left`), so the agent never waits out its own deadline.
"""

from functools import partial

from ..protocol import HubError, emit
from ..turns import TurnState

_IN_FLIGHT = {TurnState.SUBMITTING, TurnState.STREAMING, TurnState.INTERRUPTING}


def take_over(runtime, session: dict) -> bool:
    """Make `session`, an owner read of another Mac's conversation, the
    conversation of `runtime`'s Mac; refused while its turn is under way.
    True when it took a turn its revoked Mac had left in flight."""
    session_id, owner = session["id"], session["device_id"]
    if not session["stored_id"]:
        # A Codex draft has no conversation yet: it stays its Mac's.
        raise HubError("session_not_found", "Session unavailable to this device")
    previous = runtime.peers.get(owner)
    state = TurnState(session["status"])
    # Only a Mac still paired can have a turn under way: revoking one
    # cancels its turns (`DeviceRuntime.revoke`).
    if runtime.store.devices.is_active(owner):
        _refuse_while_under_way(runtime, previous, session_id, owner, state)
    # A turn its revoked Mac left in flight was cut by the revocation: never
    # resent, it is told to the next turn (`runtime.send`).
    cut = state in _IN_FLIGHT
    status = TurnState.OUTCOME_UNKNOWN if cut else state
    runtime.store.chat.move(session_id, runtime.device, session, status.value)
    if previous is not None:
        let_go(previous, session_id)
    return cut


def _refuse_while_under_way(runtime, previous, session_id, owner, state) -> None:
    """A turn in flight, a send of its Mac being admitted or a history being
    loaded for it, and a turn of this run whose outcome is unknown, all keep
    the conversation where it is."""
    admitting = previous is not None and (
        previous.conversations.waiting(session_id) or session_id in previous.resumes.loading
    )
    if state in _IN_FLIGHT or admitting:
        name = _device_name(runtime.store, owner)
        raise HubError(
            "session_busy",
            f"The Mac «{name}» has a turn in progress in this conversation; wait for it to finish",
            numbers={"device_name": name},
        )
    if (
        state is TurnState.OUTCOME_UNKNOWN
        and previous is not None
        and session_id in previous.turn_ids
    ):
        name = _device_name(runtime.store, owner)
        raise HubError(
            "turn_outcome_unknown",
            f"The outcome of the previous turn, sent from the Mac «{name}», is uncertain; open a new session (session.new) or wait for reconciliation",
            numbers={"device_name": name},
        )


def let_go(runtime, session_id: str) -> None:
    """What `runtime` held live of a conversation another Mac now has. No
    turn is under way, so its questions and its turn's work are already gone
    when it ended; they are dropped here anyway, never left to a Mac that can
    no longer answer them."""
    for key in [key for key, owned in runtime.bindings.items() if owned == session_id]:
        del runtime.bindings[key]
        runtime.resumed_message_counts.pop(key, None)
    for held in (
        runtime.turn_ids,
        runtime.ui_turns,
        runtime.work,
        runtime.interrupt_deadlines,
        runtime.events.previews,
        runtime.events.retries,
        runtime.events.streams,
    ):
        held.pop(session_id, None)
    runtime.forget_requests({session_id})
    runtime.touched()
    runtime.offer(emit("state.snapshot", runtime.snapshot()))


def _device_name(store, device: str) -> str:
    return next((row["name"] for row in store.devices.active() if row["id"] == device), device)


def held_elsewhere(runtime, agent_id: str, live_id: str) -> bool:
    """Whether a Mac other than `runtime`'s has the conversation the agent's
    live session `live_id` carries, live on its open connection to the agent."""
    for peer in list(runtime.peers.values()):
        if peer is runtime or peer.revoked or peer.closed:
            continue
        connection = peer.connections.get(agent_id)
        if (
            (agent_id, live_id) in peer.bindings
            and connection is not None
            and connection.connected
            and live_id in connection.live_sessions
            and peer.store.devices.is_active(peer.device)
        ):
            return True
    return False


async def release_left(runtimes) -> None:
    """Every Mac refuses the questions it left to another that no longer has
    their conversation. Only a connection that takes the agent's requests
    (Hermes's) leaves any."""
    for runtime in list(runtimes.values()):
        for agent_id, connection in list(runtime.connections.items()):
            release = getattr(connection, "release_unheld", None)
            if release is not None:
                await release(partial(held_elsewhere, runtime, agent_id))
