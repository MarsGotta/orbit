"""The agents-v1 HTTP boundary. Device credentials use their own routes."""

import asyncio
import math
from functools import partial

from fastapi import Request
from fastapi.responses import Response
from pydantic import ValidationError

from ..assistant.backend import ClarificationRequested, PermissionRequested
from ..errors import HubError, PrivateError
from ..genui import ACCESS_GROUP
from ..http_boundary import bounded_body
from ..protocol import emit
from .identity import credential, require
from .interactions import Applied, Card
from .mailbox import Mailbox
from .protocol import (
    BODY_BYTES,
    CAUSE,
    EVENTS_READ,
    KEY,
    OPAQUE,
    OUTPUT,
    VERSION,
    WAIT_SECONDS,
    Claim,
    Finished,
    UiPublish,
    output_permission,
)

# Check a parked poll for local CLI revocation or a disconnected client within
# 200 ms. New in-process events wake it immediately.
CREDENTIAL_CHECK_SECONDS = 0.2


def _credential(request):
    header = request.headers.get("authorization", "")
    return credential(header[7:] if header.startswith("Bearer ") else "")


def _key(request):
    key = request.headers.get("idempotency-key", "")
    if KEY.fullmatch(key) is None:
        raise HubError("idempotency_key_invalid", "Idempotency-Key must be a lowercase UUID", 422)
    return key


def _wait(raw: str) -> float:
    try:
        seconds = float(raw)
    except ValueError:
        seconds = float("nan")
    if not math.isfinite(seconds):
        raise HubError(
            "wait_invalid",
            "Wait must be a finite number of seconds",
            422,
            {"min_seconds": 0, "max_seconds": WAIT_SECONDS},
        )
    if not 0 <= seconds <= WAIT_SECONDS:
        raise HubError(
            "wait_out_of_range",
            "Wait is outside the polling window",
            422,
            {"seconds": seconds, "min_seconds": 0, "max_seconds": WAIT_SECONDS},
        )
    return seconds


async def _body(request, parse):
    raw = await bounded_body(request, BODY_BYTES, "agent_request")
    try:
        return parse(raw)
    except (ValidationError, UnicodeError):
        raise HubError(
            "invalid_agent_body", "The JSON body violates the agents-v1 contract", 422
        ) from None


def _validate(output):
    if OPAQUE.fullmatch(output.grant) is None:
        raise HubError("attempt_substituted", "This request does not carry an attempt grant", 409)
    if isinstance(output, Finished):
        if output.status == "failed" and output.cause is None:
            raise HubError("failure_cause_required", "A failed turn must include its cause", 422)
        if output.cause is not None and CAUSE.fullmatch(output.cause) is None:
            raise HubError(
                "failure_cause_invalid",
                "Cause must be a lowercase diagnostic code",
                422,
                {"characters": len(output.cause), "max_characters": 64},
            )


class AgentRoutes:
    def __init__(self, hub):
        self.hub = hub
        self.repository = hub.store.external_agents
        self.polling: set[str] = set()
        self.closing = False

    def stop_waiting(self) -> None:
        self.closing = True
        self.repository.notify()

    def now_ms(self):
        return round(self.hub.now() * 1000)

    async def events(self, request, after, wait: str):
        digest = _credential(request)
        caller = self.repository.authenticate(digest, EVENTS_READ)
        wait = _wait(wait)
        if wait and caller.installation_id in self.polling:
            raise HubError(
                "poll_in_progress",
                "The installation already has a long poll",
                429,
                {"count": 1, "max": 1, "max_wait_seconds": WAIT_SECONDS},
            )
        # One parked request per installation leaves room for the rest of the
        # hub's connections even if the agent opens several clients.
        if wait:
            self.polling.add(caller.installation_id)
        try:
            return await self.poll(request, digest, after, wait)
        finally:
            if wait:
                self.polling.discard(caller.installation_id)

    async def poll(self, request, digest, after, wait):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            changed = self.repository.change_event()
            _, page, cursor = self.repository.event_page(digest, after, self.now_ms())
            remaining = deadline - loop.time()
            if page or self.closing or not wait or remaining <= 0:
                body = Mailbox.pack(cursor, page)
                self.repository.authenticate(digest, EVENTS_READ)
                return Response(body, media_type="application/json")
            if await request.is_disconnected():
                return Response(status_code=499)
            try:
                async with asyncio.timeout(min(remaining, CREDENTIAL_CHECK_SECONDS)):
                    await changed.wait()
            except TimeoutError:
                pass

    async def submit(self, request, conversation, turn):
        digest = _credential(request)
        caller = self.repository.authenticate(digest)
        key = _key(request)
        output = await _body(request, OUTPUT.validate_json)
        _validate(output)
        require(caller.permissions, output_permission(output))
        device = self.repository.assignment(caller, conversation, turn)
        save = partial(self.publish, caller.agent_id, digest, conversation, turn, key, output)
        return await commit_output(self.hub, device, conversation, turn, output, save)

    def publish(self, agent_id, digest, conversation, turn, key, output):
        if isinstance(output, UiPublish):
            try:
                self.hub.access.require(agent_id, ACCESS_GROUP)
            except PrivateError as error:
                raise HubError(
                    error.code, "The agent cannot publish generated UI", error.status, error.numbers
                ) from None
        return self.repository.publish(digest, conversation, turn, key, output, self.now_ms())


async def commit_output(hub, device, conversation, turn, output, save):
    runtime = hub.runtimes.get(device)
    if runtime is None:
        return save().receipt
    async with runtime.conversations.committing(conversation):
        accepted = save()
        if accepted.fresh and runtime.turn_ids.get(conversation) == turn:
            await _deliver(runtime, conversation, turn, output, accepted)
        return accepted.receipt


async def _deliver(runtime, conversation, turn, output, accepted):
    if isinstance(output, Finished):
        await runtime.events.external_complete(
            conversation, turn, output.status, accepted.text or "", output.cause
        )
    elif accepted.text is not None:
        await runtime.events.external_text(
            conversation, turn, accepted.text, first=accepted.first_text
        )
    elif accepted.ui_message_id is not None:
        await runtime.publish(
            emit(
                "chat.ui",
                {
                    "session_id": conversation,
                    "message_id": accepted.ui_message_id,
                    "surface_id": accepted.receipt["surface_id"],
                    "revision": accepted.receipt["revision"],
                },
                turn,
            )
        )
    elif isinstance(accepted.interaction, Card):
        card = accepted.interaction
        event = (
            PermissionRequested(conversation, card.request)
            if card.kind == "approval"
            else ClarificationRequested(conversation, card.request)
        )
        await runtime.events.requested(conversation, turn, event)
    elif isinstance(accepted.interaction, Applied):
        await runtime.controls.external_receipt(
            conversation, turn, accepted.receipt["request_id"], accepted.interaction
        )


def mount(app, hub) -> AgentRoutes:
    routes = AgentRoutes(hub)

    @app.get("/v1/agents/me")
    async def me(request: Request):
        caller = routes.repository.authenticate(_credential(request))
        return {
            "version": VERSION,
            "agent_id": caller.agent_id,
            "installation_id": caller.installation_id,
            "name": caller.name,
            "permissions": list(caller.permissions),
        }

    @app.get("/v1/agents/events")
    async def events(
        request: Request,
        after: str | None = None,
        wait: str = "0",
    ):
        return await routes.events(request, after, wait)

    @app.post("/v1/agents/conversations/{conversation_id}/turns/{turn_id}/claim")
    async def claim(conversation_id: str, turn_id: str, request: Request):
        digest = _credential(request)
        routes.repository.authenticate(digest, EVENTS_READ)
        key = _key(request)
        await _body(request, Claim.model_validate_json)
        return routes.repository.claim(digest, conversation_id, turn_id, key)

    @app.post("/v1/agents/conversations/{conversation_id}/turns/{turn_id}/outputs")
    async def outputs(conversation_id: str, turn_id: str, request: Request):
        return await routes.submit(request, conversation_id, turn_id)

    return routes
