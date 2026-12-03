"""Receive a signed surface, authorize its turn, and publish its stored revision."""

from secrets import compare_digest
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import Field

from ..assistant.codex_server import CodexProcess
from ..assistant.official_tools import OfficialConnection
from ..bridge_outcomes import failure
from ..errors import HubError, PrivateError, render
from ..private_auth import PrivateModel
from ..private_route import json_response
from ..protocol import emit
from ..turns import TurnState
from . import ACCESS_GROUP, CATALOG_VERSION, TURN_BINDING_REFUSALS
from .turn import UI_TURN_TTL_SECONDS
from .validation import MAX_UI_BYTES, validate

# The signed envelope is only a few hundred bytes. Room for a second
# document's worth of bytes lets us diagnose moderately oversized specs.
# This is a separate protection for streamed HTTP allocation.
UI_REQUEST_BYTES = 2 * MAX_UI_BYTES + 1024


class Scope(PrivateModel):
    device_id: str = Field(min_length=36, max_length=36)
    session_id: str = Field(min_length=36, max_length=36)
    turn_id: str
    capability: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)


class CodexScope(PrivateModel):
    thread_id: str = Field(min_length=1)
    turn_id: str = Field(min_length=1)
    launch: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)


class Emission(PrivateModel):
    protocol: Literal["orbit_device_bridge_v1"]
    agent_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,32}$")
    scope: Scope | CodexScope | None = None
    spec: dict
    fallback: str | None = None


def request_failure(error: PrivateError):
    if error.code == "invalid_request" and error.numbers and "max_bytes" in error.numbers:
        size, maximum = error.numbers["bytes"], error.numbers["max_bytes"]
        response = render(
            "ui_request_bytes",
            f"Shorten the signed UI request from {size} received bytes to at most {maximum} bytes",
            numbers=error.numbers,
        )
        response["refusal"]["retry"] = {"kind": "after_fix"}
        return json_response(response, 413)
    return failure(error)


def _grant(runtime, scope: Scope, agent_id: str):
    if runtime is None or runtime.revoked or runtime.closed:
        raise HubError("ui_turn_scope", "This capability does not name a live device turn")
    grant = runtime.ui_turns.get(scope.session_id)
    if grant is None:
        if runtime.turn_ids.get(scope.session_id) == scope.turn_id:
            raise HubError("ui_turn_closed", "This turn has ended; answer in a new turn")
        raise HubError("ui_turn_scope", "This capability does not name a turn of this conversation")
    if (
        grant.agent_id != agent_id
        or grant.scope["turn_id"] != scope.turn_id
        or not compare_digest(grant.scope["capability"], scope.capability)
    ):
        raise HubError("ui_turn_scope", "This capability does not belong to this agent and turn")
    return grant


async def _codex_grant(service, scope: CodexScope, agent_id: str):
    for runtime in service.runtimes.values():
        session = runtime.bindings.get((agent_id, scope.thread_id))
        if session is None or runtime.revoked or runtime.closed:
            continue
        connection = runtime.connections.get(agent_id)
        process = (
            connection.sessions.get(scope.thread_id)
            if isinstance(connection, OfficialConnection)
            else None
        )
        if isinstance(process, CodexProcess):
            grant = await process.ui_grant_for(scope.launch, scope.turn_id)
            if runtime.ui_turns.get(session) is not grant:
                raise HubError("ui_turn_closed", "This turn has ended; answer in a new turn")
            return runtime, grant
    raise HubError("ui_turn_scope", "This pair does not name a live Codex conversation")


def _check_live(runtime, session_id, grant):
    if runtime.turn_state(session_id) not in {TurnState.SUBMITTING, TurnState.STREAMING}:
        raise HubError("ui_turn_closed", "This turn is no longer accepting a surface")
    if monotonic() >= grant.deadline:
        raise HubError(
            "ui_turn_expired",
            f"The capability expired after {UI_TURN_TTL_SECONDS} seconds; answer in text",
            numbers={"ttl_seconds": UI_TURN_TTL_SECONDS},
        )


async def receive(service, headers, body):
    service.check()
    identity = service.ui_auth.admit(headers, body, int(service.timestamp()), service.monotonic())
    request = Emission.model_validate_json(body)
    if service.access is None:
        raise PrivateError(503, "ui_agent_access_missing")
    agent = service.access.agent(identity if identity is not None else request.agent_id)
    if (unsupported := TURN_BINDING_REFUSALS.get(agent.kind)) is not None:
        return json_response(render(*unsupported, numbers={"kind": agent.kind}), 409)
    service.access.require(agent.id, ACCESS_GROUP)
    try:
        if request.scope is not None and (
            (agent.kind == "codex") != isinstance(request.scope, CodexScope)
            or (agent.kind == "codex" and identity != agent.id)
        ):
            raise HubError("ui_turn_scope", "This scope does not belong to the signed agent")
        return await _emit(service, agent.id, request)
    except HubError as exc:
        response = render(exc.code, exc.message, numbers=exc.numbers)
        status = 409
        if exc.code in {
            "ui_schema",
            "ui_bytes",
            "ui_component",
            "ui_property",
            "ui_nodes",
            "ui_depth",
        }:
            response["refusal"]["retry"] = {"kind": "after_fix"}
            status = 422
        elif exc.code in {"quota_exceeded", "storage_full"}:
            status = exc.http_status
        return json_response(response, status)


async def _emit(service, agent_id, request: Emission):
    scope = request.scope
    if scope is None:
        raise HubError("ui_turn_missing", "emit_ui requires an active Orbit chat turn")
    if isinstance(scope, CodexScope):
        runtime, grant = await _codex_grant(service, scope, agent_id)
    else:
        runtime = service.runtimes.get(scope.device_id)
        grant = _grant(runtime, scope, agent_id)
    session_id, turn_id = grant.scope["session_id"], grant.scope["turn_id"]
    _check_live(runtime, session_id, grant)
    if not runtime.store.devices.is_active(runtime.device):
        raise HubError("ui_turn_closed", "The paired device of this turn was revoked")
    surface = validated_surface(request)
    message_id, saved, inserted = runtime.store.chat.emit_ui(
        session_id, grant.user_message_id, surface, round(runtime.now() * 1000)
    )
    return await notify_surface(runtime, session_id, turn_id, message_id, saved, inserted)


def validated_surface(request: Emission):
    fallback = validate(request.spec, request.fallback)
    return {
        "id": str(uuid4()),
        "catalog_version": CATALOG_VERSION,
        "revision": 1,
        "spec": request.spec,
        "fallback": fallback,
    }


async def notify_surface(runtime, session_id, turn_id, message_id, saved, inserted):
    receipt = {"surface_id": saved["id"], "revision": saved["revision"]}
    if inserted and runtime is not None:
        await runtime.publish(
            emit(
                "chat.ui",
                {**receipt, "session_id": session_id, "message_id": message_id},
                turn_id,
            )
        )
    return receipt
