"""One turn of a conversation, from `chat.send` to the agent's prompt.

A send is checked (its meeting, its handover, its files, its agent), admitted
under its own conversation's admission (`Conversations.admitting`), where it
waits for the turn under way, the agent's connection opens, its session opens
or reopens and the turn commits; then the prompt goes to the agent outside
every lock. A history the agent still loads is waited for outside the
admission (`resume.Resumes`).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from ..assistant import handover
from ..assistant.backend import ImageBlock, Instructions, TextBlock
from ..assistant.orbit_context import current_orbit_instructions, turn_system_prompt
from ..attachments import Stored, turn_parts
from ..genui import draws_in_its_turn
from ..genui.turn import TurnGrant, current_grant
from ..log import report
from ..meeting_context import MeetingTurn, meeting_context, read_meeting
from ..protocol import HubError, emit
from ..storage import SESSION_MESSAGES_PAGE_LIMIT
from ..turns import TurnState, advance, can_start_turn
from .observation import observe
from .ownership import take_over
from .work import TurnWork

_UNKNOWN_OUTCOME = "The previous turn's outcome is uncertain; open a new session (session.new) or wait for reconciliation"
# What a voice note's turn tells the agent, and never shows the user.
_READ_ALOUD = "[Orbit will read your response aloud: reply in text only, without generating audio]"
# Messages of one conversation not yet through its admission. What it protects:
# each is a lane holding its text and its decrypted attachments, up to 32 MiB
# a message (`MAX_MESSAGE_ATTACHMENT_BYTES`), for as long as the turn under way
# lasts (minutes, in a long turn), so a client that repeats would otherwise
# fill the hub's memory. Why 4: the Mac sends one message each time the person speaks
# over the answer, two barge-ins in a row need 2, and this is double that; the
# Mac's real rate was not measured. It does not limit other conversations, nor
# a conversation's sends one at a time with no turn under way.
MAX_WAITING_TURNS = 4


@dataclass(frozen=True)
class UiActionTurn:
    details: dict
    accepted: Callable[[int], None]


@dataclass(frozen=True)
class AdmittedPrompt:
    text: str
    system_prompt: str


class TurnSender:
    def __init__(self, runtime):
        self.runtime = runtime
        # Conversations taken from a revoked Mac that had left a turn in
        # flight (`ownership`): their next turn says why the answer was cut.
        self.cut_by_revocation: set[str] = set()

    async def send(
        self, params, request_id: str, *, ui_action: UiActionTurn | None = None
    ) -> tuple[str, dict]:
        """Submit one chat turn on an explicit state machine.

        The conversation's admission covers admission and, without a history
        to wait for, commitment; its lock covers commitment; neither covers
        history hydration or the prompt. A reservation prevents another send
        to the same conversation while hydration is pending; controls can
        still answer.
        """
        runtime = self.runtime
        meeting = await self._meeting_turn(params) if params.meeting is not None else None
        if params.handover_from is not None:
            meeting = await self._handover_turn(params)
        # The files the turn names, refused before anything reaches an agent
        # when one is not this device's, was sent already, or crosses a ceiling.
        attached: list[Stored] = (
            await runtime.run_store(
                lambda: runtime.store.attachments.admit(
                    runtime.device, params.session_id, params.attachments
                )
            )
            if params.attachments
            else []
        )
        # Counted on arrival, with nothing awaited before its entry is added:
        # inside the admission it would already be holding its text and files,
        # and two sends could pass the ceiling together.
        waiting = runtime.conversations.waiting(params.session_id)
        if waiting >= MAX_WAITING_TURNS:
            raise HubError(
                "too_many_waiting_turns",
                f"{waiting + 1} messages would be waiting for the current turn; maximum {MAX_WAITING_TURNS}. Wait for the answer",
                numbers={"count": waiting + 1, "max": MAX_WAITING_TURNS},
            )
        async with runtime.conversations.admitting(params.session_id, request_id):
            admitted = await self._admit(params)
            session_id, agent_id, connection, binding, loading = admitted
            waits = connection is not None and runtime.resumes.must_wait(agent_id, binding, loading)
            if waits:
                runtime.resumes.reserve(session_id, agent_id)
            else:
                if connection is not None:
                    await runtime.resumes.wait_history(agent_id, binding, connection, loading)
                prompt = await self._commit(params, request_id, admitted, meeting, ui_action)
        if waits:
            try:
                await runtime.resumes.wait_history(agent_id, binding, connection, loading)
                prompt = await self._commit(params, request_id, admitted, meeting, ui_action)
            finally:
                runtime.resumes.release(session_id)
        if prompt is not None:
            # A failure here fails the turn itself: nothing reached the agent.
            blocks = await self._blocks(session_id, agent_id, prompt.text, attached)
            await self._prompt(
                session_id, agent_id, connection, binding, blocks, prompt.system_prompt
            )
        async with runtime.conversations.committing(session_id):
            if prompt is not None:
                runtime.apply_state(session_id, TurnState.STREAMING)
            # An interrupt that landed while the prompt waited already moved
            # the persisted state to interrupting; apply_state skips the
            # forbidden hop back, and this reply must not claim it either.
            status = runtime.turn_state(session_id).value
        return "chat.session", {"session_id": session_id, "status": status}

    async def _admit(self, params) -> tuple:
        """Under the conversation's admission: the agent, its connection and
        the conversation's binding there, opened or reopened."""
        runtime = self.runtime
        if not runtime.store.devices.is_active(runtime.device):
            raise HubError("revoked", "Device revoked")
        session_id = params.session_id
        session = None if session_id is None else runtime.store.chat.session(None, session_id)
        if session is not None and session["device_id"] != runtime.device:
            # Another Mac's conversation becomes this Mac's (`ownership`).
            if take_over(runtime, session):
                self.cut_by_revocation.add(session_id)
            session = runtime.store.chat.session(runtime.device, session_id)
        agent_id = self._turn_agent(params, session)
        agent = runtime.agents.get(agent_id)
        if (
            agent.new_conversations_use_agents_v1
            if session is None
            else session["external_installation_id"] is not None
        ):
            now_ms = round(runtime.now() * 1000)
            installation = runtime.store.external_agents.require_installation(
                agent_id, now_ms, None if session is None else session["external_installation_id"]
            )
            if session_id is None:
                session_id = await self._open_session(
                    params, agent_id, None, external_installation_id=installation
                )
            await self._turn_settled(session_id)
            return session_id, agent_id, None, None, False
        runtime.resumes.refuse_while_loading(session_id, agent_id)
        connection = await runtime.connect(agent_id)
        runtime.resumes.refuse_other_reopen(session_id, connection)
        if session_id is None:
            session_id = await self._open_session(params, agent_id, connection)
        elif (
            session is not None
            and agent.answers.instructions is Instructions.ON_OPENING
            and not session["stored_id"]
        ):
            await self._open_session(params, agent_id, connection, draft=session_id)
        await self._turn_settled(session_id)
        self._startable(session_id)
        binding, loading = await runtime.resumes.reopen(session_id, agent_id, connection)
        return session_id, agent_id, connection, binding, loading

    async def _turn_settled(self, session_id: str) -> None:
        """Hold this send, inside its admission, until the conversation's turn
        under way is over, its interrupt runs out of time or the runtime ends.

        Sends wait in arrival order, because the admission takes them that way.
        Nothing polls: the wait sleeps until `DeviceRuntime.wake_waiting_sends`
        says something moved, or until the interrupt's deadline on the hub's
        clock, which is the only way out with no event behind it. A turn still
        answering has no deadline and holds this send for as long as it lasts.
        """
        runtime = self.runtime
        while True:
            runtime.expire_stale_interrupt(session_id)
            state = runtime.turn_state(session_id)
            if can_start_turn(state) or state is TurnState.OUTCOME_UNKNOWN:
                return
            self._refuse_after_the_end()
            deadline = runtime.interrupt_deadlines.get(session_id)
            await runtime.until_woken(None if deadline is None else deadline - runtime.now())

    def _refuse_after_the_end(self) -> None:
        """Refused when this device was revoked or its runtime closed; a
        revocation closes the runtime too, and it is the cause to name."""
        runtime = self.runtime
        if runtime.revoked or not runtime.store.devices.is_active(runtime.device):
            raise HubError("revoked", "Device revoked")
        if runtime.closed:
            raise HubError(
                "session_resume_closed", "The Orbit session closed; the message was not sent"
            )

    async def _open_session(
        self,
        params,
        agent_id: str,
        connection,
        *,
        external_installation_id: str | None = None,
        draft: str | None = None,
    ) -> str:
        runtime = self.runtime
        agent = runtime.agents.get(agent_id)
        if connection is None:
            runtime_id = stored_id = str(uuid4())
            epoch = ""
        else:
            system_prompt = ""
            if agent.answers.instructions is Instructions.ON_OPENING:
                with runtime.store.read_snapshot() as db:
                    system_prompt = turn_system_prompt(runtime.store, db, draft)
            scope = current_orbit_instructions.set(system_prompt)
            try:
                created = await agent.integration.start(
                    agent_id, agent.name, connection.create_session, round(runtime.now() * 1000)
                )
            finally:
                current_orbit_instructions.reset(scope)
            runtime_id, stored_id, epoch = created.session_id, created.stored_id, connection.epoch
        if runtime.revoked or not runtime.store.devices.is_active(runtime.device):
            raise HubError("revoked", "Device revoked")
        if draft is None:
            session_id = runtime.store.chat.create_session(
                runtime.device,
                agent_id,
                runtime_id,
                stored_id,
                epoch,
                runtime.now(),
                external_installation_id=external_installation_id,
            )
        else:
            runtime.store.chat.resume_session(runtime.device, draft, runtime_id, stored_id, epoch)
            session_id = draft
        if connection is not None:
            runtime.bindings[agent_id, runtime_id] = session_id
        if params.handover_from is not None:
            source = runtime.store.chat.session(None, params.handover_from)
            handover.record(
                runtime.store, session_id, params.handover_from, runtime.agents.owner(source)
            )
        return session_id

    def _turn_agent(self, params, session: dict | None) -> str:
        """The agent a turn goes to: the one it names, or else its session's,
        or else the default; refused before anything reaches an agent."""
        agents = self.runtime.agents
        # A Mac remembers the id it was told, `default` included.
        asked = None if params.agent_id is None else agents.known(params.agent_id)
        if asked is not None:
            named = agents.get(asked)
            if session is None:
                return named.id
        if session is None:
            # The primary: the agent that answers when none is named.
            return agents.primary_id
        owner = agents.owner(session)
        if asked is not None and asked != owner:
            # A conversation is one agent's: its history lives with that agent.
            owner_name = agents.by_id[owner].name if owner in agents.by_id else owner
            raise HubError(
                "agent_mismatch",
                f"This conversation belongs to {owner_name} («{owner}»), not «{params.agent_id}»; open a new conversation to speak with another agent",
                numbers={"session_agent_id": owner, "agent_id": params.agent_id},
            )
        # A conversation whose agent has left the configuration.
        return agents.get(owner).id

    async def _commit(
        self, params, request_id: str, admitted: tuple, meeting, ui_action
    ) -> AdmittedPrompt | None:
        """Commit the turn under its conversation's lock; the text for the agent."""
        session_id, agent_id, connection, binding, _ = admitted
        runtime = self.runtime
        async with runtime.conversations.committing(session_id):
            self._refuse_after_the_end()
            if connection is not None and (
                runtime.connections.get(agent_id) is not connection
                or not connection.connected
                or binding["epoch"] != connection.epoch
                or binding["runtime_id"] not in connection.live_sessions
            ):
                raise HubError(
                    "session_resume_connection_lost",
                    f"The connection was lost with {runtime.agent_name(agent_id)} before sending the message; the message was not sent",
                )
            runtime.expire_stale_interrupt(session_id)
            state = self._startable(session_id)
            return await self._commit_turn(
                params,
                request_id,
                session_id,
                agent_id,
                state,
                meeting,
                ui_action,
                mailbox=connection is None,
            )

    def _startable(self, session_id: str) -> TurnState:
        """The conversation's state, refused when no turn may start in it: one
        is under way, or one this run of the hub sent has an unknown outcome
        (never resent over: it may already have reached the agent). An unknown
        outcome this run never recorded was cut by a restart (`turns`)."""
        runtime = self.runtime
        state = runtime.turn_state(session_id)
        if state is TurnState.OUTCOME_UNKNOWN:
            if session_id in runtime.turn_ids:
                raise HubError("turn_outcome_unknown", _UNKNOWN_OUTCOME)
            return state
        if not can_start_turn(state):
            raise HubError("session_busy", "Wait or interrupt the current turn")
        return state

    async def _commit_turn(
        self, params, request_id, session_id, agent_id, state, meeting, ui_action, *, mailbox
    ) -> AdmittedPrompt | None:
        runtime = self.runtime
        tracked_input_type = (
            "interface action"
            if ui_action is not None
            else runtime.input_tracker.consume(runtime.device, params.text)
        )
        input_type = "ongoing voice call" if params.call_active else tracked_input_type
        sent = meeting.text if meeting is not None else params.text
        header = f"[Orbit · {runtime.device_name} · {input_type}]"
        if params.voice is not None and meeting is None:
            # Orbit reads the answer to a voice note aloud: audio the agent
            # made itself would be a file on the server Orbit never plays.
            header += "\n" + _READ_ALOUD
        upstream_text = f"{header}\n{sent}"
        now_ms = round(runtime.now() * 1000)
        agent = runtime.agents.get(agent_id)
        text = meeting.visible if meeting is not None else params.text
        with runtime.store.transaction() as db:
            system_prompt = (
                turn_system_prompt(runtime.store, db, session_id)
                if not mailbox and agent.answers.instructions is Instructions.WITH_EACH_MESSAGE
                else ""
            )
            user_message_id = self._save_user(session_id, params, text, now_ms, ui_action, db)
            if mailbox:
                runtime.store.external_agents.admit(
                    db,
                    agent_id,
                    session_id,
                    request_id,
                    user_message_id,
                    now_ms,
                    kind="message.received" if ui_action is None else "ui.action",
                    data=(
                        {"text": sent, "context": header, "attachments": list(params.attachments)}
                        if ui_action is None
                        else ui_action.details
                    ),
                )
                submitting = advance(TurnState.IDLE, TurnState.SUBMITTING)
                runtime.store.chat.set_status(
                    session_id, advance(submitting, TurnState.STREAMING).value, transaction=db
                )
        runtime.events.previews.pop(session_id, None)
        runtime.events.retries.pop(session_id, None)
        runtime.turn_ids[session_id] = request_id
        runtime.work[session_id] = TurnWork(now_ms)
        runtime.commit(request_id)
        if not mailbox:
            if state is not TurnState.IDLE:
                # A closed turn first returns to idle before submitting.
                runtime.store.chat.set_status(session_id, TurnState.IDLE.value)
            runtime.store.chat.set_status(
                session_id, advance(TurnState.IDLE, TurnState.SUBMITTING).value
            )
        if not mailbox and draws_in_its_turn(agent.kind):
            runtime.ui_turns[session_id] = TurnGrant.issue(
                agent_id, runtime.device, session_id, request_id, user_message_id
            )
        # Adopt the action turn, including its history row identity, before
        # the agent can stream. The Mac did not submit a local text turn for it.
        if ui_action is not None:
            ui_action.accepted(user_message_id)
            runtime.touched()
            await runtime.publish(emit("state.snapshot", observe(runtime, session_id)))
        # Publish before the prompt: upstream may emit before its acknowledgement.
        await runtime.publish(emit("chat.session", {"session_id": session_id}, request_id))
        if state is TurnState.OUTCOME_UNKNOWN:
            await self._say_cut(session_id, request_id, agent_id)
        self.cut_by_revocation.discard(session_id)
        if mailbox:
            runtime.store.external_agents.notify()
            return None
        return AdmittedPrompt(upstream_text, system_prompt)

    async def _say_cut(self, session_id: str, request_id: str, agent_id: str) -> None:
        """The turn is told the previous answer was cut, and by what."""
        cause = (
            "the Mac that sent it was revoked"
            if session_id in self.cut_by_revocation
            else "the hub has restarted since then"
        )
        await self.runtime.events.status(
            session_id,
            request_id,
            "warning",
            f"The previous response from {self.runtime.agent_name(agent_id)} did not arrive: it was cut and {cause}",
        )

    def _save_user(self, session_id, params, text, now_ms, ui_action, transaction):
        # The visible text of a meeting question excludes its transcript.
        return self.runtime.store.chat.append_message(
            session_id,
            "user",
            text,
            now_ms=now_ms,
            kind="ui_action" if ui_action is not None else ("voice" if params.voice else "text"),
            duration_ms=params.voice.duration_ms if params.voice is not None else None,
            client_id=params.client_id,
            attachments=params.attachments,
            ui_action=ui_action.details if ui_action is not None else None,
            transaction=transaction,
        )

    async def _prompt(
        self, session_id, agent_id, connection, binding, blocks, system_prompt
    ) -> None:
        runtime = self.runtime
        try:
            marker = current_grant.set(runtime.ui_turns.get(session_id))
            orbit_instructions = current_orbit_instructions.set(system_prompt)
            try:
                await connection.prompt(binding["runtime_id"], blocks)
            finally:
                current_orbit_instructions.reset(orbit_instructions)
                current_grant.reset(marker)
        except HubError as exc:
            # The submit may have reached the agent; never resend it. A terminal
            # event observed during the RPC keeps its more authoritative state.
            async with runtime.conversations.committing(session_id):
                runtime.ui_turns.pop(session_id, None)
                if exc.code == "session_runtime_not_found":
                    connection.live_sessions.discard(binding["runtime_id"])
                    runtime.resumed_message_counts.pop((agent_id, binding["runtime_id"]), None)
                    runtime.store.chat.set_status(session_id, TurnState.FAILED.value)
                    await runtime.changed()
                elif exc.code == "attachment_refused":
                    # The agent refused a file before the prompt went: the
                    # turn never started, and its staged images were taken back.
                    runtime.store.chat.set_status(session_id, TurnState.FAILED.value)
                    await runtime.changed()
                else:
                    runtime.apply_state(session_id, TurnState.OUTCOME_UNKNOWN)
            raise

    async def _blocks(self, session_id: str, agent_id: str, text: str, attached: list[Stored]):
        """The turn's content: its text, what it says of its files and the
        images that go with it (`attachments.turn_parts`, off the loop)."""
        runtime = self.runtime
        if not attached:
            return (TextBlock(text),)
        images = runtime.agents.get(agent_id).backend.capabilities.images
        try:
            said, carried = await asyncio.to_thread(turn_parts, attached, images)
        except Exception as exc:
            report(event="attachment_render_failed", code="attachment_unreadable")
            async with runtime.conversations.committing(session_id):
                runtime.store.chat.set_status(session_id, TurnState.FAILED.value)
                await runtime.changed()
            raise HubError(
                "attachment_unreadable",
                "Could not prepare message attachments for the agent; the message was not sent",
                numbers={"cause": "render_failed"},
            ) from exc
        return (
            TextBlock(f"{text}\n\n{said}"),
            *(
                ImageBlock(image.attachment_id, image.name, image.mime, image.data)
                for image in carried
            ),
        )

    async def _handover_turn(self, params) -> MeetingTurn:
        """The first turn of a conversation handed over from another one,
        started on any of the person's Macs: what was said there and the
        question, refused before anything reaches an agent when there is no
        question to carry. The conversation handed over stays where it is."""
        runtime = self.runtime
        source = runtime.store.chat.session(None, params.handover_from)
        if not source["stored_id"]:
            raise HubError(
                "conversation_not_started",
                "Send the first message before handing over this draft",
                409,
            )
        page = await runtime.run_store(
            lambda: runtime.store.chat.session_messages(
                None, params.handover_from, None, SESSION_MESSAGES_PAGE_LIMIT
            )
        )
        turn = handover.handover_turn(
            page["messages"],
            page["total"],
            params.text,
            runtime.agent_name(runtime.agents.owner(source), starts=True),
        )
        if turn is None:
            raise HubError(
                "handover_no_question",
                "This conversation has no unanswered question to hand over; write the question",
                numbers={"messages": page["total"]},
            )
        return turn

    async def _meeting_turn(self, params) -> MeetingTurn:
        """The question with the meeting the hub holds; refused as
        `meeting_not_found` before anything reaches the agent."""
        runtime = self.runtime
        meeting = params.meeting
        lines, started, pending, language = await runtime.run_store(
            lambda: read_meeting(runtime.store, runtime.device, meeting.recording_id)
        )
        elapsed = None if started is None else round(runtime.now() * 1000) - started
        return meeting_context(
            params.text,
            meeting.recording_id,
            meeting.title,
            meeting.minutes,
            lines,
            elapsed,
            pending,
            language,
        )
