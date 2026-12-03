"""The typed agents-v1 tool catalogue and invocation boundary."""

import json
from functools import partial

from fastapi import Request
from httpx import Response
from jsonschema import Draft202012Validator
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from orbit_mcp.config import Config
from orbit_mcp.hub import HubClient, HubClientError
from orbit_mcp.server import build_server
from orbit_mcp.tools import generated_ui

from ..assistant.access import TOOL_GROUP
from ..errors import HubError, PrivateError, render
from ..genui import COMPONENTS_TOOL_NAME, TOOL_NAME, UI_TOOL_NAMES
from .protocol import EVENTS_READ
from .routes import _body, _credential, _key
from .tool_access import ToolAttempt, ToolCall, permission_for
from .tool_services import ToolServices


def _server(clock, agent_id=None, device="", *, local_request=None):
    config = Config("", None, None, device, {device: device}, agent_id=agent_id)
    return build_server(config, HubClient(config, local_request=local_request), clock=clock)


def _validate(tool, arguments):
    try:
        json.dumps(arguments, ensure_ascii=False, allow_nan=False).encode()
        # Kimen's own validators report the document path, rule and limits.
        if tool.name in UI_TOOL_NAMES:
            return
        # Validate before MCP's coercing argument model drops unknown keys.
        schema = {**tool.input_schema, "additionalProperties": False}
        error = next(Draft202012Validator(schema).iter_errors(arguments), None)
    except (ValueError, RecursionError):
        raise HubError("invalid_parameters", "Tool arguments must be valid JSON", 422) from None
    if error is not None:
        field = ".".join(str(part) for part in error.absolute_path) or "arguments"
        raise HubError(
            "invalid_parameters",
            "Tool arguments violate the catalogue schema",
            422,
            {"field": field},
        )


async def _invoke(server, name, arguments):
    try:
        if name == COMPONENTS_TOOL_NAME:
            return generated_ui.lookup(arguments)
        if name == TOOL_NAME:
            return await generated_ui.call(server.hub_client, arguments, None)
        return await server.call_tool(name, arguments)
    except ToolError as exc:
        if isinstance(exc.__cause__, (PrivateError, HubError, HubClientError, ValidationError)):
            raise exc.__cause__ from None
        raise


def _refusal(exc):
    if isinstance(exc, PrivateError):
        return HubError(
            exc.code,
            "The tool request was refused",
            exc.status,
            {
                **(exc.numbers or {}),
                **(exc.detail or {}),
            },
        )
    if isinstance(exc, HubClientError):
        detail = exc.detail.get("refusal", {})
        return HubError(exc.code, "The tool request was refused", exc.status or 422, detail)
    return HubError("invalid_parameters", "Tool arguments violate the service schema", 422)


async def _transport(services, path, body):
    # A transport response gives the shared HubClient all its ordinary response
    # validation and refusal handling without signing a request or opening a socket.
    try:
        response = await services.call(path, body)
    except PrivateError as exc:
        details = {**(exc.numbers or {}), **(exc.detail or {})}
        response = render(exc.code, "The tool request was refused", numbers=details)
        return Response(exc.status, json=response)
    except ValidationError:
        raise HubClientError("invalid_parameters", 422) from None
    return Response(response.status_code, content=response.body)


async def _call(app, hub, catalogue, name, request):
    digest = _credential(request)
    hub.store.external_agents.authenticate(digest, EVENTS_READ)
    call = await _body(request, ToolCall.model_validate_json)
    tool = next(
        (item for item in await catalogue.tool_definitions(include_ui=True) if item.name == name),
        None,
    )
    if tool is None or permission_for(name) is None:
        raise HubError("tool_not_found", "This Orbit tool does not exist", 404)
    key = _key(request) if name == "orbit_perform_action" else None
    attempt = ToolAttempt(hub, digest, name, call)
    receipt_only = name in {"orbit_action_result", "orbit_perform_action"}
    try:
        caller, device = attempt.check(receipt_only=receipt_only)
        _validate(tool, call.arguments)
        if (selected := call.arguments.get("device")) is not None:
            devices = hub.device_bridge.device_inventory(device)
            if selected != device and all(row["name"] != selected for row in devices):
                raise HubError("device_outside_turn", "The tool must use the turn's device", 403)
        services = ToolServices(attempt, app.state.vault, key)
        server = _server(
            hub.now, caller.agent_id, device, local_request=partial(_transport, services)
        )
        result = await _invoke(server, name, call.arguments)
        attempt.check(receipt_only=receipt_only)
    except (PrivateError, HubClientError, ValidationError) as exc:
        raise _refusal(exc) from None
    return result.model_dump(by_alias=True, exclude_none=True)


def mount(app, hub):
    catalogue = _server(hub.now)

    @app.get("/v1/agents/tools")
    async def tools(request: Request):
        caller = hub.store.external_agents.authenticate(_credential(request))
        _, groups = hub.access.groups(caller.agent_id)
        definitions = await catalogue.tool_definitions(include_ui=True)
        return {
            "tools": [
                tool.model_dump(by_alias=True, exclude_none=True)
                for tool in definitions
                if permission_for(tool.name) in caller.permissions
                and groups.get(TOOL_GROUP.get(tool.name), True)
            ]
        }

    @app.post("/v1/agents/tools/{name}")
    async def call_tool(name: str, request: Request):
        return await _call(app, hub, catalogue, name, request)
