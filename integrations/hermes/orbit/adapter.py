"""Hermes gateway adapter for Orbit's pull mailbox."""

import asyncio
import hashlib
import json
import logging
import sqlite3
from pathlib import Path

from gateway.config import Platform
from gateway.platforms._shared import get_scoped_secret
from gateway.platforms.base import (
    BasePlatformAdapter,
    MessageEvent,
    ProcessingOutcome,
    SendResult,
)
from gateway.session_context import bound_session_key, get_session_env
from hermes_constants import get_hermes_home

from .protocol import (
    POLL_SECONDS,
    PROGRESS_UPDATES,
    TEXT_CHARS,
    Attempt,
    Hub,
    Journal,
    OrbitError,
    key,
    tool_body,
)

logger = logging.getLogger(__name__)
USER_ID = "orbit-user"
CLOSED = {"attempt_substituted", "turn_closed", "conversation_unassigned"}
INPUT = {"message.received", "ui.action"}


def configured():
    return bool(
        get_scoped_secret("ORBIT_HUB_URL")
        and (get_scoped_secret("ORBIT_AGENT_TOKEN") or get_scoped_secret("ORBIT_AGENT_TOKEN_FILE"))
    )


def credential():
    if token := get_scoped_secret("ORBIT_AGENT_TOKEN"):
        return token.strip()
    path = Path(get_scoped_secret("ORBIT_AGENT_TOKEN_FILE", "")).expanduser()
    if not path.is_absolute():
        raise ValueError("Set ORBIT_AGENT_TOKEN_FILE to an absolute path")
    return path.read_text().strip()


def context_attempt(adapter, chat=None):
    if not bound_session_key() or get_session_env("HERMES_SESSION_PLATFORM") != "orbit":
        return None
    if chat is not None and chat != get_session_env("HERMES_SESSION_CHAT_ID"):
        return None
    return adapter.live_attempt(
        get_session_env("HERMES_SESSION_CHAT_ID"),
        get_session_env("HERMES_SESSION_MESSAGE_ID"),
    )


class OrbitAdapter(BasePlatformAdapter):
    supports_async_delivery = False
    REQUIRES_EDIT_FINALIZE = True

    def __init__(self, config, plugin):
        super().__init__(config, Platform("orbit"))
        self.plugin = plugin
        self.home = get_hermes_home()
        self.gateway_runner = getattr(self, "gateway_runner", None)
        self.attempts = {}
        self.poller = None
        self.hub = None
        self.journal = None
        self.namespace = ""
        self.closing = set()

    async def connect(self, *, is_reconnect=False):
        try:
            self.hub = Hub(get_scoped_secret("ORBIT_HUB_URL", ""), credential())
            me = await self.hub.request("me")
            if me.get("version") != "agents-v1":
                raise OrbitError("agents_v1_required")
            self.namespace = hashlib.sha256(
                f"{self.hub.origin}\n{me['installation_id']}".encode()
            ).hexdigest()
            catalogue = await self.hub.request("tools")
            for tool in catalogue["tools"]:
                self.register_tool(tool)
            self.journal = Journal(self.home / "orbit", self.namespace)
        except (OrbitError, OSError, ValueError, KeyError, sqlite3.Error) as exc:
            code = exc.code if isinstance(exc, OrbitError) else "orbit_configuration_invalid"
            logger.error("Orbit connection failed (%s)", code)
            if self.hub:
                await self.hub.close()
            return False
        self.poller = asyncio.create_task(self.poll(), name="orbit-mailbox")
        self._mark_connected()
        return True

    async def disconnect(self):
        if self.poller:
            self.poller.cancel()
            await asyncio.gather(self.poller, return_exceptions=True)
            self.poller = None
        await self.cancel_background_tasks()
        if self.closing:
            await asyncio.gather(*self.closing, return_exceptions=True)
        self.attempts.clear()
        if self.journal:
            self.journal.db.close()
            self.journal = None
        if self.hub:
            await self.hub.close()
            self.hub = None
        self._mark_disconnected()

    async def get_chat_info(self, chat_id):
        return {"chat_id": chat_id, "name": "Orbit", "type": "dm"}

    async def poll(self):
        cursor = None
        page = None
        while True:
            try:
                if getattr(self.gateway_runner, "_startup_restore_in_progress", False):
                    # Hermes queues early inputs and calls its completion hook before execution.
                    # Sample the gate once per second while leaving the Orbit mailbox untouched.
                    await asyncio.sleep(1)
                    continue
                if page is None:
                    params = {"wait": POLL_SECONDS if cursor is not None else 0}
                    if cursor is not None:
                        params["after"] = cursor
                    page = await self.hub.request("events", params=params)
                    # Preserve the returned page if a claim committed but its HTTP reply was lost.
                    # In a later GET, the hub no longer includes that claimed input.
                    page["events"].reverse()
                while page["events"]:
                    await self.accept(page["events"][-1])
                    page["events"].pop()
                await self.recover()
                cursor = page["cursor"]
                page = None
            except OrbitError as exc:
                if exc.code in {"cursor_expired", "cursor_invalid"}:
                    cursor, page = None, None
                    continue
                logger.warning("Orbit mailbox (%s)", exc.code)
                if exc.status in {401, 403}:
                    return
                # A paused hub or one retiring an earlier poll must not be hit in a tight loop.
                await asyncio.sleep(1)

    async def recover(self):
        for event, conversation, turn, claim_key, running in self.journal.pending():
            if event in self.attempts:
                continue
            attempt = self.make_attempt(event, conversation, turn, claim_key)
            if await self.claim(attempt):
                cause = "hermes_execution_interrupted" if running else "hermes_input_unavailable"
                await self.finish(attempt, "uncertain", cause)

    def make_attempt(self, event, conversation, turn, claim_key):
        chat = f"{self.namespace}-{conversation}"
        return Attempt(event, conversation, turn, claim_key, chat)

    async def claim(self, attempt):
        try:
            receipt = await self.hub.request(
                attempt.path + "/claim", body={}, request_key=attempt.claim_key
            )
        except OrbitError as exc:
            if exc.code not in CLOSED | {"turn_cancelled"}:
                raise
            self.journal.remove(attempt.event)
            return False
        attempt.grant = receipt["grant"]
        return True

    async def accept(self, event):
        if event["type"] in INPUT:
            await self.submit(event)
            return
        attempt = next(
            (
                entry
                for entry in self.attempts.values()
                if entry.turn == event["turn_id"] and entry.conversation == event["conversation_id"]
            ),
            None,
        )
        if attempt is None:
            return
        if event["type"] == "turn.cancel_requested":
            await self.cancel(attempt)
        elif event["type"] in {"approval.responded", "clarification.responded"}:
            await self.respond(attempt, event)

    async def submit(self, event):
        event_id, conversation, turn = (
            event["event_id"],
            event["conversation_id"],
            event["turn_id"],
        )
        if event_id in self.attempts:
            return
        claim_key, running = self.journal.prepare(event_id, conversation, turn)
        attempt = self.make_attempt(event_id, conversation, turn, claim_key)
        if not await self.claim(attempt):
            return
        if running:
            await self.finish(attempt, "uncertain", "hermes_execution_interrupted")
            return
        payload = event["data"]
        text = (
            payload["text"]
            if event["type"] == "message.received"
            else ("Orbit interface action: " + json.dumps(payload, ensure_ascii=False))
        )
        if event["type"] == "message.received" and payload.get("attachments"):
            references = json.dumps(payload["attachments"], ensure_ascii=False)
            text += f"\n\nOrbit attachment IDs are {references}."
        source = self.build_source(chat_id=attempt.chat, user_id=USER_ID, message_id=event_id)
        context = event.get("orbit_context")
        system_prompt = None
        if isinstance(context, dict) and context.get("version") == 1:
            prompt = context.get("system_prompt")
            if isinstance(prompt, str):
                system_prompt = prompt or None
        ingress = MessageEvent(
            text=text,
            source=source,
            message_id=event_id,
            allow_gateway_control=False,
            channel_prompt=system_prompt,
        )
        self.journal.started(event_id)
        self.attempts[event_id] = attempt
        await self.handle_message(ingress)

    async def output(self, attempt, kind, output_key=None, **data):
        output_key = output_key or key()
        request = {"grant": attempt.grant, "type": kind, **data}
        try:
            return await self.hub.request(
                attempt.path + "/outputs", body=request, request_key=output_key
            )
        except OrbitError as exc:
            if exc.code != "hub_connection_lost":
                raise
            # One replay can recover a lost ack. The same key and JSON name the
            # original publication even after the turn has closed.
            return await self.hub.request(
                attempt.path + "/outputs", body=request, request_key=output_key
            )

    async def finish(self, attempt, status, cause=None):
        data = {"status": status, **({"cause": cause} if cause else {})}
        try:
            await self.output(attempt, "turn.finished", **data)
        except OrbitError as exc:
            if exc.code == "turn_cancelled" and status != "cancelled":
                await self.finish(attempt, "cancelled")
            elif exc.code not in CLOSED and exc.code != "turn_cancelled":
                raise
        self.journal.remove(attempt.event)

    async def cancel(self, attempt):
        first_stop = not attempt.cancelled
        attempt.cancelled = True
        attempt.active = False
        source = self.build_source(chat_id=attempt.chat, user_id=USER_ID, message_id=attempt.event)
        session_key = self._event_session_key(MessageEvent(text="", source=source))
        if first_stop and self.gateway_runner:
            await self.gateway_runner._interrupt_and_clear_session(
                session_key,
                source,
                interrupt_reason="stop",
                invalidation_reason="orbit_stop",
            )
        if first_stop:
            await self.cancel_session_processing(session_key)
        await self.finish(attempt, "cancelled")
        self.attempts.pop(attempt.event, None)

    def live_attempt(self, chat, event):
        attempt = self.attempts.get(event)
        return attempt if attempt and attempt.active and attempt.chat == chat else None

    def register_tool(self, tool):
        name = tool["name"]

        def invoke(arguments, *, session_id=None):
            attempt = context_attempt(self)
            if (
                attempt is None
                or not session_id
                or session_id != get_session_env("HERMES_SESSION_ID")
            ):
                return tool_body(OrbitError("orbit_input_context_required"))
            try:
                action_key = (
                    self.journal.reserve_effect(attempt.event)
                    if name == "orbit_perform_action"
                    else None
                )
                result = self.hub.invoke(name, attempt, arguments, action_key)
            except sqlite3.Error:
                return tool_body(OrbitError("orbit_action_key_save_failed"))
            except OrbitError as exc:
                return tool_body(exc)

            if any(block.get("type") == "image" for block in result.get("content", [])):
                from mcp.types import CallToolResult
                from tools.mcp_tool_content import _mcp_result_with_native_images
                from tools.mcp_tool_handlers import _render_call_tool_result

                images = []
                text = _render_call_tool_result(
                    CallToolResult.model_validate(result), "orbit", images
                )
                return _mcp_result_with_native_images(text, images)
            return json.dumps(result, ensure_ascii=False)

        self.plugin.register_tool(
            name=name,
            toolset="orbit",
            schema={
                "name": name,
                "description": tool["description"],
                "parameters": tool["inputSchema"],
            },
            handler=invoke,
        )

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        meta = metadata or {}
        anchor = reply_to or meta.get("reply_to_message_id")
        attempt = self.live_attempt(chat_id, anchor)
        if attempt is None:
            return SendResult(success=False, error="orbit_input_context_required")
        if meta.get("expect_edits"):
            return await self.edit_message(chat_id, anchor, content)
        if meta.get("notify") and not meta.get("_interim_send"):
            attempt.final = content[:TEXT_CHARS]
        return SendResult(success=True, message_id=anchor)

    async def edit_message(self, chat_id, message_id, content, *, finalize=False, metadata=None):
        attempt = self.live_attempt(chat_id, message_id)
        if attempt is None:
            return SendResult(success=False, error="orbit_input_context_required")
        text = content[:TEXT_CHARS]
        if finalize:
            attempt.final = text
        elif text != attempt.progress and attempt.sequence < PROGRESS_UPDATES:
            attempt.sequence += 1
            try:
                await self.output(attempt, "text.progress", seq=attempt.sequence, text=text)
            except OrbitError as exc:
                return SendResult(success=False, error=exc.code)
            attempt.progress = text
        return SendResult(success=True, message_id=message_id)

    async def on_processing_complete(self, event, outcome):
        attempt = self.live_attempt(event.source.chat_id, event.message_id)
        if attempt is None:
            return
        attempt.active = False
        # The base adapter still holds this session's processing guard during the hook.
        # Release it before closing in Orbit, which can immediately admit the next input.
        current = asyncio.current_task()
        task = asyncio.create_task(self.settle_after_processing(current, attempt, event, outcome))
        self.closing.add(task)
        task.add_done_callback(self.closing.discard)

    async def settle_after_processing(self, current, attempt, event, outcome):
        await asyncio.gather(current, return_exceptions=True)
        if attempt.cancelled:
            return
        try:
            async with attempt.receipt_lock:
                status, cause = await self.result(event, outcome)
                if status == "completed" and attempt.final.strip():
                    await self.output(attempt, "message", text=attempt.final)
                await self.finish(attempt, status, cause)
        except OrbitError as exc:
            if exc.code == "turn_cancelled":
                await self.finish(attempt, "cancelled")
            elif exc.code in CLOSED:
                self.journal.remove(attempt.event)
            else:
                logger.warning("Orbit turn delivery (%s)", exc.code)
        finally:
            self.attempts.pop(attempt.event, None)

    async def result(self, event, outcome):
        if outcome == ProcessingOutcome.CANCELLED:
            return "uncertain", "hermes_execution_interrupted"
        if outcome == ProcessingOutcome.FAILURE:
            return "failed", "hermes_processing_failed"
        if self.gateway_runner is None:
            return "completed", None
        from gateway.session_authorities import authority_for_home
        from gateway.session_results import admission_result
        from hermes_state_runtime import find_session_admission

        source = event.source
        session_key = self._event_session_key(event)
        authority = authority_for_home(self.gateway_runner, self.home)
        if authority is not None:
            session_id = authority.logical_owner(
                self.gateway_runner.session_store.peek_session_id(session_key)
            )
            identity = json.dumps(
                [
                    source.profile,
                    "orbit",
                    source.chat_id,
                    source.thread_id,
                    source.user_id,
                ],
                separators=(",", ":"),
            )
            row = await asyncio.to_thread(
                find_session_admission,
                authority.db,
                principal_id="messaging:" + identity,
                session_id=session_id,
                request_id=event.message_id,
            )
            if row:
                saved = await asyncio.to_thread(admission_result, authority.db, row["admission_id"])
                result = (saved or {}).get("result", {})
                if result.get("failed") or result.get("error"):
                    return "failed", "hermes_execution_failed"
                if result.get("interrupted"):
                    return "uncertain", "hermes_execution_interrupted"
                if saved:
                    return "completed", None
        return "uncertain", "hermes_execution_result_missing"

    async def _send_exec_approval_prompt(self, prompt):
        from gateway.run import _redact_approval_command
        from tools.approval import list_gateway_approvals

        attempt = context_attempt(self, prompt.chat_id)
        if attempt is None:
            return SendResult(success=False, error="orbit_input_context_required")
        # Hermes gives the adapter display text and the session key. Match the native
        # queue before publishing a card, so two concurrent approvals cannot swap decisions.
        matching = [
            entry
            for entry in list_gateway_approvals(prompt.session_key)
            if _redact_approval_command(entry.get("command")) == prompt.command
            and entry.get("description") == prompt.description
        ]
        if len(matching) != 1:
            return SendResult(success=False, error="orbit_approval_request_identity_ambiguous")
        # The agents-v1 card carries at most 2048 characters of description.
        return await self.interaction(
            attempt,
            "approval",
            (prompt.session_key, matching[0]["request_id"]),
            description=f"{prompt.description}\n{prompt.command}"[:2048],
        )

    async def send_clarify(
        self, chat_id, question, choices, clarify_id, session_key, metadata=None
    ):
        attempt = context_attempt(self, chat_id)
        if attempt is None:
            return SendResult(success=False, error="orbit_input_context_required")
        data = {"question": question, **({"choices": choices} if choices else {})}
        return await self.interaction(attempt, "clarification", clarify_id, **data)

    async def interaction(self, attempt, kind, target, **data):
        try:
            receipt = await self.output(attempt, kind + ".request", **data)
        except OrbitError as exc:
            return SendResult(success=False, error=exc.code)
        request_id = receipt["request_id"]
        attempt.interactions[request_id] = kind, target
        return SendResult(success=True, message_id=request_id)

    async def respond(self, attempt, event):
        async with attempt.receipt_lock:
            await self.apply_decision(attempt, event)

    async def apply_decision(self, attempt, event):
        from tools.approval import resolve_gateway_approval
        from tools.clarify_gateway import resolve_gateway_clarify

        event_id = event["event_id"]
        data = event["data"]
        request_id = data["request_id"]
        if event_id not in attempt.inflight_decisions:
            kind, target = attempt.interactions.pop(request_id, (None, None))
            applied = False
            if attempt.active and kind == "approval" and event["type"] == "approval.responded":
                session_key, approval_id = target
                applied = bool(
                    resolve_gateway_approval(session_key, data["choice"], request_id=approval_id)
                )
            elif (
                attempt.active
                and kind == "clarification"
                and event["type"] == "clarification.responded"
            ):
                applied = resolve_gateway_clarify(target, data["answer"])
            attempt.inflight_decisions[event_id] = applied
        try:
            await self.output(
                attempt,
                "interaction.receipt",
                event_id,
                request_id=request_id,
                applied=attempt.inflight_decisions[event_id],
            )
        except OrbitError as exc:
            if exc.code not in CLOSED | {"turn_cancelled", "interaction_expired"}:
                raise
