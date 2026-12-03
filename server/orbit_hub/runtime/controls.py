"""A conversation's controls: interrupting its turn, answering its questions.

Each runs whole under its conversation's lock, in arrival order, never behind
another conversation. Only an interrupt also waits for the sends of its
conversation admitted before it (`Conversations.controlling`), so it reaches
the turn it names. An answer names a question of a turn already sent: waiting
for a send queued behind that turn would wait for the answer itself.
"""

import asyncio
from dataclasses import replace

from ..assistant.backend import UnreadableReceipt
from ..interactions import public_receipt
from ..protocol import HubError
from ..turns import INTERRUPT_DEADLINE_SECONDS, TurnState, advance

# A Mac response lane may wait through a 25-second long poll and leave five
# seconds to send back the receipt. The decision stays in the mailbox if the
# confirmation arrives later. This does not limit time to answer the card.
RECEIPT_WAIT_SECONDS = 30


class Controls:
    def __init__(self, runtime):
        self.runtime = runtime
        self.external_waiters: dict[tuple[str, int], tuple] = {}
        for session, card in runtime.store.external_agents.interactions.pending(runtime.device):
            runtime.pending[card.request.request_id] = (session, card.kind, card.request)

    async def handle(self, method: str, params) -> tuple[str, dict]:
        runtime = self.runtime
        conversations = runtime.conversations
        # An external turn already admitted owns its durable mailbox entry.
        # Its Stop can take the commit lock directly, without waiting behind a
        # successor that itself needs this turn to stop. A Stop for a queued
        # send still waits for that send's admission.
        external = runtime.external_session(params.session_id)
        if external and method != "chat.interrupt":
            return await self.answer_external(method, params)
        targets_external = external and method == "chat.interrupt"
        current_external = targets_external and (
            runtime.turn_ids.get(params.session_id) == params.turn_id
        )
        entered = (
            conversations.controlling(params.session_id, params.turn_id)
            if method == "chat.interrupt" and not current_external
            else conversations.committing(params.session_id)
        )
        async with entered:
            if not runtime.store.devices.is_active(runtime.device):
                raise HubError("revoked", "Device revoked")
            if targets_external:
                return await self.interrupt_external(params)
            binding, connection = runtime.require_live(params.session_id)
            if method == "chat.interrupt":
                return await self.interrupt(params, binding, connection)
            return await self.answer(method, params, binding, connection)

    async def interrupt(self, params, binding: dict, connection) -> tuple[str, dict]:
        runtime = self.runtime
        runtime.safety_target("chat.interrupt", params)
        await connection.cancel(binding["runtime_id"])
        state = runtime.turn_state(params.session_id)
        if state in {TurnState.SUBMITTING, TurnState.STREAMING}:
            # Only the agent's acknowledgement of the interruption request
            # moves a live turn to interrupting; the deadline after which
            # it becomes outcome_unknown starts here. A late submit ACK
            # cannot move interrupting back to streaming.
            runtime.store.chat.set_status(
                params.session_id, advance(state, TurnState.INTERRUPTING).value
            )
            runtime.interrupt_deadlines[params.session_id] = (
                runtime.now() + INTERRUPT_DEADLINE_SECONDS
            )
            # A send may have started waiting while the agent took the cut,
            # when the turn had no deadline to wake it.
            runtime.wake_waiting_sends()
        return "chat.interrupted", {"session_id": params.session_id, "status": "requested"}

    async def interrupt_external(self, params) -> tuple[str, dict]:
        runtime = self.runtime
        runtime.safety_target("chat.interrupt", params)
        waiting = runtime.store.external_agents.cancel(
            runtime.device, params.session_id, params.turn_id, round(runtime.now() * 1000)
        )
        self.retire_external(params.session_id, "turn_cancelled")
        if waiting:
            runtime.touched()
        else:
            await runtime.events.external_complete(
                params.session_id, params.turn_id, "cancelled", ""
            )
        return "chat.interrupted", {"session_id": params.session_id, "status": "requested"}

    def _pending(self, kind: str, params):
        """The question being answered, refused when it is not this turn's."""
        runtime = self.runtime
        pending = runtime.pending.get(params.request_id)
        if pending is None or pending[:2] != (params.session_id, kind):
            raise HubError(
                "interaction_not_found",
                "Request belongs to another session, is unknown or has expired",
            )
        if (
            kind == "approval"
            and params.turn_id is not None
            and params.turn_id != runtime.turn_ids.get(params.session_id)
        ):
            raise HubError("stale_turn", "The response does not belong to the current turn")
        if kind == "approval":
            choices = pending[2].choices
            allowed = ("once", "deny") if choices is None else choices
            if params.answer() not in allowed:
                raise HubError(
                    "approval_not_allowed",
                    f"The agent does not offer «{params.answer()[:64]}» in this request; it offers {len(allowed)}: {', '.join(choice[:64] for choice in allowed[:8])}",
                )
        return pending

    async def answer_external(self, method, params):
        runtime = self.runtime
        session = params.session_id
        repo = runtime.store.external_agents
        kind = "approval" if method == "approval.respond" else "clarify"
        async with runtime.conversations.committing(session):
            pending = self._pending(kind, params)
            turn = runtime.turn_ids.get(session)
            question_id = None if kind == "approval" else params.question_id
            value = params.answer() if kind == "approval" else params.answer
            sequence = repo.interactions.decide(
                runtime.device,
                session,
                turn,
                pending[2].request_id,
                kind,
                value,
                question_id,
            )
            waiter = asyncio.get_running_loop().create_future()
            key = (session, sequence)
            self.external_waiters[key] = (waiter, kind, params, pending)
            repo.notify()
        # The receipt is another caller's output on this turn. Holding its
        # commit lock here would keep that caller (and Stop) from entering.
        try:
            async with asyncio.timeout(RECEIPT_WAIT_SECONDS):
                return await waiter
        except TimeoutError:
            raise HubError(
                "interaction_receipt_timeout",
                "The agent has not confirmed applying the decision",
                numbers={"seconds": RECEIPT_WAIT_SECONDS, "request_id": params.request_id},
            ) from None
        finally:
            self.external_waiters.pop(key, None)

    async def external_receipt(self, session, turn, request_id, applied):
        runtime = self.runtime
        waiting = self.external_waiters.get((session, applied.sequence))
        if waiting is not None and not waiting[0].done():
            waiter, kind, params, pending = waiting
            current = runtime.pending.get(params.request_id) is pending
            response = self._resolved(kind, params, pending, turn, current, applied.answer)
            waiter.set_result(response)
            return
        # A receipt can outlive the Mac's response lane or the hub process.
        # The next snapshot still reflects the committed result.
        key = runtime.request_key(session, request_id) or request_id
        if applied.remaining is None:
            runtime.pending.pop(key, None)
        else:
            card = applied.remaining
            runtime.pending[key] = (session, card.kind, card.request)
        await runtime.changed()

    def retire_external(self, session, cause):
        self.runtime.forget_requests({session})
        for (owner, _), (waiter, _, params, _) in self.external_waiters.items():
            if owner == session and not waiter.done():
                waiter.set_exception(
                    HubError(
                        "outcome_unknown",
                        "The turn stopped before the agent confirmed the decision",
                        numbers={"cause": cause, "request_id": params.request_id},
                    )
                )

    async def answer(self, method, params, binding: dict, connection) -> tuple[str, dict]:
        runtime = self.runtime
        kind = "approval" if method == "approval.respond" else "clarify"
        pending = self._pending(kind, params)
        runtime_id = binding["runtime_id"]
        agent_id = runtime.agents.owner(binding)
        turn_id = runtime.turn_ids.get(params.session_id)
        epoch = connection.epoch

        def still_current() -> bool:
            # An entry's object identity is its generation: every request/partial
            # update replaces the tuple, including reuse of an identical request ID.
            # The event reader remains unlocked and can expire/complete/replace it.
            return (
                runtime.pending.get(params.request_id) is pending
                and turn_id is not None
                and runtime.turn_ids.get(params.session_id) == turn_id
                and runtime.connections.get(agent_id) is connection
                and connection.connected
                and connection.epoch == epoch
                and runtime_id in connection.live_sessions
                and not runtime.revoked
                and runtime.store.devices.is_active(runtime.device)
                and runtime.store.chat.session(runtime.device, params.session_id)["status"]
                == "streaming"
            )

        # The backend knows the request by its own id.
        upstream_id = pending[2].request_id
        try:
            if kind == "approval":
                answered = await connection.respond_permission(
                    runtime_id, upstream_id, choice=params.answer()
                )
            else:
                answered = await connection.respond_clarification(
                    runtime_id, upstream_id, params.answer, params.question_id
                )
        except UnreadableReceipt:
            if still_current():
                runtime.pending.pop(params.request_id, None)
                await runtime.changed()
            raise
        return self._resolved(kind, params, pending, turn_id, still_current(), answered)

    def _resolved(self, kind, params, pending, turn_id, current: bool, answered):
        runtime = self.runtime
        remaining, receipt = public_receipt(answered)
        if not current:
            # Preserve a genuinely applied historical ACK, but never use it
            # to mutate a terminal/replaced interaction. Clients must consume
            # this response without clearing pending; the snapshot is current.
            receipt = {**receipt, "stale_interaction": True, "turn_id": turn_id}
        elif not remaining:
            runtime.pending.pop(params.request_id, None)
        elif kind == "clarify":
            # Batch replies acknowledge individual qids. Reconnection must
            # not present an already answered question as still pending.
            updated = pending[2]
            if updated.questions is not None:
                updated = replace(
                    updated,
                    questions=tuple(
                        question
                        for question in updated.questions
                        if question.get("qid") in receipt["remaining"]
                    ),
                )
            runtime.pending[params.request_id] = (params.session_id, kind, updated)
        # Boundary emits the result first, then this authoritative cached snapshot.
        runtime.touched()
        name = "interaction.expired" if receipt["status"] == "expired" else "interaction.resolved"
        return name, {"session_id": params.session_id, "request_id": params.request_id, **receipt}
