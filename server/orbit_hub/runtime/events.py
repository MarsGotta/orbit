"""What an agent's connection says, turned into the frames the Mac reads.

One handler per kind of event. An event names its agent's live session; the
runtime's bindings map it to the Orbit conversation and its turn. Upstream
events are observed facts: a terminal one closes the turn whatever sub-state
the hub had recorded.
"""

import asyncio
from dataclasses import replace

from ..assistant.activity import mac_step, public_item
from ..assistant.backend import (
    ActivityItem,
    Asked,
    AssistantConnection,
    AssistantEvent,
    ClarificationRequested,
    ConnectionLost,
    HistoryLoaded,
    MessageChunk,
    MessageComplete,
    PermissionRequest,
    PermissionRequested,
    RequestExpired,
    StatusNotice,
    TurnError,
    TurnFailed,
    UnreadableUpdate,
)
from ..assistant.deletion import one_at_a_time
from ..assistant.delivery_markers import MarkerStream, without_markers
from ..errors import render
from ..interactions import pending_data
from ..log import logger, report
from ..protocol import HubError, emit
from ..turns import TurnState
from .macs import named_device
from .observation import observe, remember_preview, set_preview
from .ownership import held_elsewhere, release_left

_IN_FLIGHT = {TurnState.SUBMITTING, TurnState.STREAMING, TurnState.INTERRUPTING}


class TurnEvents:
    def __init__(self, runtime):
        self.runtime = runtime
        # The answer each conversation streams, by its turn, whose delivery
        # markers are held back (`delivery_markers`): one per conversation.
        self.previews: dict[str, str] = {}
        self.retries: dict[str, str] = {}
        self.streams: dict[str, tuple[str, MarkerStream]] = {}

    async def on_event(self, agent_id: str, event: AssistantEvent) -> Asked | None:
        """One event from this device's connection to the agent `agent_id`;
        for a question, what became of it (`EventSink`)."""
        runtime = self.runtime
        if isinstance(event, ConnectionLost):
            await self.connection_lost(agent_id)
            return None
        if isinstance(event, PermissionRequested | ClarificationRequested):
            return await self.asked(agent_id, event)
        if not runtime.store.devices.is_active(runtime.device):
            return None
        key = (agent_id, event.session_id)
        if self._resume_progress(key, event):
            return None
        session_id = runtime.bindings.get(key)
        if session_id is None:
            return None
        if isinstance(event, UnreadableUpdate):
            # Never a turn event: an unreadable update must not end or retire anything.
            await self.status(session_id, runtime.turn_ids.get(session_id), "warning", event.text)
            return None
        turn_id = runtime.turn_ids.get(session_id)
        if turn_id is None:
            return None
        if isinstance(event, TurnFailed):
            await self.fail_turn(agent_id, session_id, turn_id, event)
        elif isinstance(event, TurnError):
            await self._turn_error(agent_id, key, session_id, turn_id, event)
        elif isinstance(event, MessageChunk):
            text = self._stream(session_id, turn_id).feed(event.text)
            if text:
                remember_preview(self.previews, session_id, text)
                self.progress(session_id)
                data = {"session_id": session_id, "text": text}
                await runtime.publish(emit("chat.delta", data, turn_id))
        elif isinstance(event, MessageComplete):
            await self.complete(agent_id, key, session_id, turn_id, event)
        elif isinstance(event, RequestExpired):
            await self.expired(session_id, turn_id, event)
        elif isinstance(event, StatusNotice):
            await self.status(session_id, turn_id, event.kind, event.text)
        elif isinstance(event, ActivityItem):
            self.progress(session_id)
            # Live only: neither stored nor in the snapshot. A Mac that
            # reconnects mid-turn sees the steps that follow. Their count
            # and what they used stay with the answer (`runtime.work`).
            item = public_item(event)
            if (device := self._item_device(event)) is not None:
                item["device"] = device
            if (work := runtime.work.get(session_id)) is not None:
                work.record(item)
            await runtime.publish(emit("chat.item", {"session_id": session_id, **item}, turn_id))
        return None

    async def asked(self, agent_id: str, event) -> Asked:
        """A question of the agent: shown when this Mac has its conversation
        and its turn; else left to the Mac that has the conversation, which
        the agent asks on its own connection; else refused with the cause."""
        runtime = self.runtime
        session_id = runtime.bindings.get((agent_id, event.session_id))
        turn_id = runtime.turn_ids.get(session_id) if session_id is not None else None
        if not runtime.store.devices.is_active(runtime.device):
            cause = Asked.DEVICE_REVOKED
        elif session_id is None:
            cause = Asked.NO_MAC_HAS_CONVERSATION
        elif turn_id is None:
            cause = Asked.NO_TURN_UNDER_WAY
        else:
            await self.requested(session_id, turn_id, event)
            return Asked.SHOWN
        if held_elsewhere(runtime, agent_id, event.session_id):
            return Asked.ANOTHER_MAC
        return cause

    def _item_device(self, event: ActivityItem) -> dict | None:
        """The Mac a tool step reaches: the one its call names, as orbit-mcp
        resolves the name, or else this runtime's, the Mac of the turn. None
        for a step that reaches no Mac, or names one the hub does not have
        (its tool refuses it as `unknown_device`)."""
        reaches, named = mac_step(event.tool or "", event.arguments)
        if not reaches:
            return None
        runtime = self.runtime
        if named is None:
            return {"id": runtime.device, "name": runtime.device_name}
        return named_device(runtime.store, runtime.peers, named)

    async def external_text(self, session_id: str, turn_id: str, text: str, *, first: bool) -> None:
        runtime = self.runtime
        previous = self.previews.get(session_id, "" if first else None)
        set_preview(self.previews, session_id, text)
        current = self.previews[session_id]
        if current == previous:
            return
        if previous is not None and current.startswith(previous):
            data = {"session_id": session_id, "text": current[len(previous) :]}
            await runtime.publish(emit("chat.delta", data, turn_id))
        else:
            # A replacement or a lost preview uses the Mac's authoritative turn view.
            runtime.touched()
            await runtime.publish(emit("state.snapshot", observe(runtime, session_id)))

    async def external_complete(self, session_id, turn_id, status, text, cause=None) -> None:
        runtime = self.runtime
        self.previews.pop(session_id, None)
        runtime.controls.retire_external(session_id, "turn_" + status)
        runtime.work.pop(session_id, None)
        if status in {"failed", "uncertain"}:
            code = "external_turn_failed" if status == "failed" else "outcome_unknown"
            detail = (
                "The external agent reported a failed turn"
                if status == "failed"
                else "The turn's outcome is uncertain"
            )
            data = render(
                code,
                detail,
                payload={"session_id": session_id},
                numbers={"cause": cause} if cause else None,
            )
            await runtime.publish(emit("error", data, turn_id))
        else:
            data = {
                "session_id": session_id,
                "text": text,
                "status": "success" if status == "completed" else "cancelled",
                "persisted": True,
            }
            await runtime.publish(emit("chat.completed", data, turn_id))
        await runtime.changed()

    def _stream(self, session_id: str, turn_id: str) -> MarkerStream:
        """The turn's stream; a new turn's replaces what an earlier one left."""
        streaming = self.streams.get(session_id)
        if streaming is None or streaming[0] != turn_id:
            streaming = self.streams[session_id] = (turn_id, MarkerStream())
        return streaming[1]

    def _resume_progress(self, key, event) -> bool:
        """A reopen's history event, which no turn event is; True when handled."""
        runtime = self.runtime
        if isinstance(event, HistoryLoaded):
            runtime.resumes.record_progress(key, "complete" if event.loaded else "failed")
            return True
        if not (isinstance(event, TurnError) and event.cause == "history_unreadable"):
            return False
        if runtime.resumes.record_progress(key, "failed"):
            return True
        connection = runtime.connections.get(key[0])
        return (
            key in runtime.bindings
            and connection is not None
            and key[1] not in connection.live_sessions
        )

    async def connection_lost(self, agent_id: str) -> None:
        runtime = self.runtime
        runtime.resumes.connection_lost(agent_id)
        # Only this agent's sessions lost their connection.
        lost = {session for (agent, _), session in runtime.bindings.items() if agent == agent_id}
        for session_id in lost:
            if runtime.turn_state(session_id) not in _IN_FLIGHT:
                continue
            runtime.store.chat.set_status(session_id, "outcome_unknown")
            data = {
                "session_id": session_id,
                "code": "outcome_unknown",
                "message": f"The connection was lost with {runtime.agent_name(agent_id)}; check the history before continuing",
            }
            await runtime.publish(emit("error", data, runtime.turn_ids.get(session_id)))
        runtime.forget_requests(lost)
        for session_id in lost:
            runtime.ui_turns.pop(session_id, None)
            self.streams.pop(session_id, None)
            self.previews.pop(session_id, None)
            self.retries.pop(session_id, None)
        runtime.resumed_message_counts = {
            key: count
            for key, count in runtime.resumed_message_counts.items()
            if key[0] != agent_id
        }
        runtime.interrupt_deadlines = {
            session: deadline
            for session, deadline in runtime.interrupt_deadlines.items()
            if session not in lost
        }
        await runtime.changed()
        # The questions other Macs left to this one, which can no longer answer them.
        await release_left(runtime.peers)

    def progress(self, session_id: str) -> None:
        if self.retries.pop(session_id, None) is not None:
            self.runtime.touched()

    async def status(self, session_id: str, turn_id: str | None, kind: str, text: str) -> None:
        if kind in {"retrying_openai", "retrying_anthropic"}:
            self.retries[session_id] = kind
        elif kind == "thinking":
            self.retries.pop(session_id, None)
        data = {"session_id": session_id, "kind": kind, "text": text}
        await self.runtime.publish(emit("chat.status", data, turn_id))
        if kind in {"retrying_openai", "retrying_anthropic", "thinking"}:
            await self.runtime.changed()

    async def fail_turn(
        self, agent_id: str, session_id: str, turn_id: str, failure: TurnFailed | None = None
    ) -> None:
        """End the turn as failed: for the cause the backend named in
        `failure`, or, without one, the backend's terminal error."""
        runtime = self.runtime
        if runtime.turn_ids.get(session_id) != turn_id:
            return
        runtime.ui_turns.pop(session_id, None)
        self.streams.pop(session_id, None)
        self.previews.pop(session_id, None)
        self.retries.pop(session_id, None)
        # A terminal upstream event is an observed fact, not a decision: it
        # closes the turn whatever sub-state the hub had recorded.
        runtime.store.chat.set_status(session_id, "failed")
        runtime.interrupt_deadlines.pop(session_id, None)
        runtime.forget_requests({session_id})
        if failure is None:
            data = {
                "session_id": session_id,
                "code": "upstream_turn_failed",
                "message": f"{runtime.agent_name(agent_id, starts=True)} finished the turn without a final response; it will not be repeated",
            }
        else:
            data = render(
                failure.code,
                failure.message,
                payload={"session_id": session_id},
                numbers=failure.numbers,
            )
        await runtime.publish(emit("error", data, turn_id))
        await runtime.changed()

    async def _turn_error(self, agent_id, key, session_id, turn_id, event: TurnError) -> None:
        runtime = self.runtime
        if event.cause == "terminal":
            await self.fail_turn(agent_id, session_id, turn_id)
        elif (session_id, turn_id) not in runtime.reconciliations:
            connection = runtime.connections.get(agent_id)
            runtime.reconciliations[(session_id, turn_id)] = asyncio.create_task(
                self.reconcile_error(connection, agent_id, key[1], session_id, turn_id)
            )

    async def reconcile_error(
        self,
        connection: AssistantConnection,
        agent_id: str,
        runtime_id: str,
        session_id: str,
        turn_id: str,
    ) -> None:
        runtime = self.runtime
        try:
            stopped = await connection.turn_stopped(runtime_id)
            if runtime.turn_ids.get(session_id) != turn_id:
                return
            if runtime.store.chat.session(runtime.device, session_id)["status"] != "streaming":
                return
            if stopped:
                await self.fail_turn(agent_id, session_id, turn_id)
            else:
                await self.status(
                    session_id,
                    turn_id,
                    "warning",
                    f"{runtime.agent_name(agent_id, starts=True)} reported an error; the turn is not confirmed finished",
                )
        except HubError:
            if runtime.turn_ids.get(session_id) == turn_id:
                await self.status(
                    session_id,
                    turn_id,
                    "warning",
                    f"Could not check the turn with {runtime.agent_name(agent_id)}; you can interrupt or open a new session",
                )
        except Exception:  # noqa: BLE001 - a background task's failure is reported, never lost
            report(
                "reconcile_error_failed",
                "internal_error",
                device=runtime.device,
                session=session_id,
            )
        finally:
            runtime.reconciliations.pop((session_id, turn_id), None)

    async def complete(self, agent_id, key, session_id, turn_id, event: MessageComplete) -> None:
        runtime = self.runtime
        self.streams.pop(session_id, None)
        self.previews.pop(session_id, None)
        self.retries.pop(session_id, None)
        text, removed = without_markers(event.text)
        if removed:
            logger.info(
                "delivery_markers_removed",
                extra={
                    "event": "delivery_markers_removed",
                    "device": runtime.device,
                    "session": session_id,
                    "numbers": {"markers": removed},
                },
            )
        status = event.status
        is_resumed = key in runtime.resumed_message_counts
        resumed_count = runtime.resumed_message_counts.pop(key, None)
        resume_failed = event.history_unreadable and is_resumed
        # Failed output remains a live partial, never an authoritative history message.
        persisted = True
        warning_code: str | None = None
        work = runtime.work.pop(session_id, None)
        grant = runtime.ui_turns.pop(session_id, None)
        if status != "error" and (text or grant):
            now_ms = round(runtime.now() * 1000)
            summary = work.summary(now_ms) if work is not None else None
            try:
                visible = (
                    runtime.store.chat.finish_ui_answer(
                        session_id, grant.user_message_id, text, summary
                    )
                    if grant is not None
                    else None
                )
                if visible is not None:
                    _, text = visible
                elif text:
                    runtime.store.chat.append_message(
                        session_id, "assistant", text, now_ms=now_ms, work=summary
                    )
            except HubError as exc:
                # The turn still ends, even when keeping its final text fails.
                persisted = False
                warning_code = exc.code
        # A terminal upstream event is an observed fact, not a decision:
        # it closes the turn whatever sub-state the hub had recorded.
        runtime.store.chat.set_status(session_id, "failed" if status == "error" else "completed")
        runtime.interrupt_deadlines.pop(session_id, None)
        runtime.forget_requests({session_id})
        completed: dict = {
            "session_id": session_id,
            "text": "" if resume_failed else text,
            "status": status,
            "persisted": persisted,
        }
        if warning_code is not None:
            completed["warning"] = warning_code
        await runtime.publish(emit("chat.completed", completed, turn_id))
        if resume_failed:
            await self._resume_unreadable(agent_id, key, session_id, turn_id, resumed_count)
        await runtime.changed()

    async def _resume_unreadable(self, agent_id, key, session_id, turn_id, count) -> None:
        runtime = self.runtime
        if (connection := runtime.connections.get(agent_id)) is not None:
            connection.live_sessions.discard(key[1])
        count_text = (
            f"({count} messages in the last segment)" if count is not None else "while resuming"
        )
        data = {
            "session_id": session_id,
            "code": "session_resume_history_unreadable",
            "message": f"{runtime.agent_name(agent_id, starts=True)} could not read stored history {count_text}; this turn failed and will not be repeated. You can send a new message to resume again",
        }
        await runtime.publish(emit("error", data, turn_id))

    async def requested(self, session_id, turn_id, event) -> None:
        runtime = self.runtime
        self.progress(session_id)
        kind, name = (
            ("approval", "approval.required")
            if isinstance(event, PermissionRequested)
            else ("clarify", "clarify.required")
        )
        request = event.request
        if isinstance(request, PermissionRequest) and request.deletes is not None:
            # One command that deletes at a time: no `session` or
            # `always`, here where the answer is checked.
            request = replace(request, choices=one_at_a_time(request.choices))
        request_id = runtime.new_request_key(session_id, request.request_id)
        runtime.pending[request_id] = (session_id, kind, request)
        data = {"session_id": session_id, **pending_data(kind, request, request_id)}
        await runtime.publish(emit(name, data, turn_id))
        await runtime.changed()

    async def expired(self, session_id, turn_id, event: RequestExpired) -> None:
        runtime = self.runtime
        request_id = runtime.request_key(session_id, event.request_id)
        if request_id is None:
            # Not pending here: told as the backend named it, as before.
            request_id = event.request_id
        else:
            runtime.pending.pop(request_id, None)
        data = {"session_id": session_id, "request_id": request_id}
        await runtime.publish(emit("interaction.expired", data, turn_id))
        await runtime.changed()
