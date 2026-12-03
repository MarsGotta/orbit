"""Publish a declarative surface for the invocation's admitted chat turn."""

import json
import os
import re
from importlib.resources import files

from mcp.types import CallToolResult, Tool

from orbit_hub.genui import (
    CATALOG_VERSION,
    CODEX_LAUNCH_ENV,
    CODEX_TURN_METADATA,
    COMPONENTS_TOOL,
    PATH,
    SCHEMA,
    TOOL,
    TURN_ENV,
    TURN_METADATA,
)
from orbit_hub.genui.action import MAX_UI_ACTION_BYTES
from orbit_hub.genui.validation import MAX_UI_BYTES, MAX_UI_DEPTH, MAX_UI_NODES, MAX_UI_SURFACES

from ..hub import HubClientError
from ..refusals import error_result
from .runner import ok, text

# Bound work and the number of examples charged to one lookup. Four names
# cover a container and three controls in a small form; larger requests split.
MAX_UI_COMPONENT_NAMES = 4
# Bound the UTF-8 result text sent back to the model. 32 KiB fits the complete
# chart contract after factoring repeated prop profiles, with room for other
# small components. This bounds lookup output, independently of emit_ui input.
MAX_UI_COMPONENT_REPLY_BYTES = 32_768
_COMPONENT_NAMES = frozenset(COMPONENTS_TOOL["inputSchema"]["properties"]["names"]["items"]["enum"])
_ARTIFACTS = files("orbit_hub.genui").joinpath("artifacts")
_EXAMPLES = json.loads(_ARTIFACTS.joinpath("catalog-examples.json").read_text(encoding="utf-8"))
_GUIDE_TEXT = _ARTIFACTS.joinpath("catalog-prompt.txt").read_text(encoding="utf-8")
_GUIDE_SECTIONS = re.split(
    r"^### <([^>]+)>\n", _GUIDE_TEXT.split("## Example (valid)", 1)[0], flags=re.MULTILINE
)
_GUIDES = dict(zip(_GUIDE_SECTIONS[1::2], _GUIDE_SECTIONS[2::2], strict=True))
_ORBIT_GUIDANCE = (
    "Use plain text for a direct answer. Use a surface for a choice, form, or visual "
    "comparison. Supply an equivalent plain-text fallback. "
    "Declare each action in top-level actions and bind its name on the control. "
    "For a form, collect maps result keys to input node IDs. "
    "A gesture arrives as a new user turn in the same conversation, for example "
    'UI action "choose_bay" on surface <id>: {"bay":"Four"}. '
    "Use native approval for permissions. Surface bytes count compact UTF-8 JSON with fallback. "
    "Action bytes include the whole submission. The root is depth 1. Use the refusal path and "
    "rule to fix the document with ui_components, or the measured and maximum values to reduce "
    "it. Keep an accepted surface. Answer in text if emission is unavailable."
)


def definitions() -> tuple[Tool, ...]:
    emit = (
        "Publish one Kimen surface in this Orbit chat turn for a choice, form, or visual "
        "comparison. Use plain text when it suffices. Read ui_components first for the guide "
        "and contracts. Supply a plain-text fallback."
    )
    lookup = (
        f"Read Orbit's surface guide plus props, slots, actions and examples "
        f"for 1 to {MAX_UI_COMPONENT_NAMES} component names."
    )
    return (
        Tool.model_validate({**TOOL, "description": emit}),
        Tool.model_validate({**COMPONENTS_TOOL, "description": lookup}),
    )


def lookup(arguments: dict) -> CallToolResult:
    names = arguments.get("names")
    if set(arguments) != {"names"} or not isinstance(names, list):
        return refusal("ui_components_arguments", "Provide a names array of component tags")
    count = len(names)
    if not 1 <= count <= MAX_UI_COMPONENT_NAMES:
        return refusal(
            "ui_components_count",
            f"Requested {count} names; request 1 to {MAX_UI_COMPONENT_NAMES} per call",
            {"count": count, "min_names": 1, "max_names": MAX_UI_COMPONENT_NAMES},
        )
    for name in names:
        if not isinstance(name, str):
            return refusal("ui_components_arguments", "Every component name must be a string")
        if name not in _COMPONENT_NAMES:
            excerpt = name[:80]
            return refusal(
                "ui_component",
                f"{excerpt!r} is outside the Orbit chat UI catalog",
                {"component": excerpt},
            )
    payload = json.dumps(
        {
            "catalog_version": CATALOG_VERSION,
            "limits": {
                "bytes": MAX_UI_BYTES,
                "nodes": MAX_UI_NODES,
                "depth": MAX_UI_DEPTH,
                "surfaces": MAX_UI_SURFACES,
                "action_bytes": MAX_UI_ACTION_BYTES,
            },
            "guidance": _ORBIT_GUIDANCE,
            "components": {name: _component(name) for name in dict.fromkeys(names)},
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    size = len(payload.encode("utf-8"))
    if size > MAX_UI_COMPONENT_REPLY_BYTES:
        return refusal(
            "ui_components_bytes",
            f"The contracts take {size} bytes, above the {MAX_UI_COMPONENT_REPLY_BYTES}-byte limit; request fewer names",
            {"bytes": size, "max_bytes": MAX_UI_COMPONENT_REPLY_BYTES},
        )
    return ok(text(payload))


def _component(name: str) -> dict:
    schema = SCHEMA["$defs"][name]
    guide = _GUIDES[name].strip()
    if name == "ki-button":
        guide = guide.replace(
            "an action name fires on `ki-change`",
            "a named action fires on click, or on `ki-change` for a toggle",
        )
    contract = {"schema": schema, "guide": guide, "example": _EXAMPLES[name]}
    if name == "ki-chart":
        properties = schema["properties"]
        contract["schema"] = {**schema, "properties": {**properties, "props": {"type": "object"}}}
        contract["chart_props"] = _chart_props(properties["props"]["anyOf"])
        # The flattened prop declaration repeats chart_props. Keep the
        # defaults here, as the schema does not describe them.
        props, events_header, events = guide.partition("- Events")
        defaults = [line for line in props.splitlines() if "(default: " in line]
        contract["guide"] = "\n".join(
            [
                "See chart_props for the plot's constraints. Defaults:",
                *defaults,
                events_header + events,
            ]
        )
    return contract


def _chart_props(plots: list[dict]) -> dict:
    """Share equal property constraints while preserving every plot branch."""
    known = {}
    profiles = {}
    variants = []
    for plot in plots:
        properties = plot["properties"]
        ids = []
        for name, schema in properties.items():
            if name == "type":
                continue
            key = (name, json.dumps(schema, sort_keys=True))
            if key not in known:
                profile = str(len(known) + 1)
                known[key] = profile
                profiles[profile] = {"name": name, "schema": schema}
            ids.append(known[key])
        variants.append(
            {"type": properties["type"]["const"], "required": plot["required"], "profiles": ids}
        )
    return {
        "use": "Choose a type, then use just the properties and required names of its variant.",
        "profiles": profiles,
        "variants": variants,
    }


def refusal(code: str, message: str, details: dict | None = None) -> CallToolResult:
    return CallToolResult(
        content=[text(f"{code}: {message}")],
        structured_content=details,
        is_error=True,
    )


def turn_scope(context):
    # Claude gets a new MCP environment for every turn. API agents multiplex
    # their turns over one translator and supply per-invocation MCP metadata.
    if value := os.environ.get(TURN_ENV):
        return json.loads(value)
    metadata = (context.request_context.meta or {}) if context is not None else {}
    if not (launch := os.environ.get(CODEX_LAUNCH_ENV)):
        return metadata.get(TURN_METADATA)
    thread_id = metadata.get("threadId")
    turn_metadata = metadata.get(CODEX_TURN_METADATA)
    if not isinstance(turn_metadata, dict):
        return None
    turn_id = turn_metadata.get("turn_id")
    if (
        not isinstance(thread_id, str)
        or not thread_id
        or thread_id != turn_metadata.get("thread_id")
        or not isinstance(turn_id, str)
        or not turn_id
    ):
        return None
    return {"thread_id": thread_id, "turn_id": turn_id, "launch": launch}


async def call(hub, arguments, context) -> CallToolResult:
    if hub is None:
        return refusal("ui_bridge_missing", "The translator has no configured hub")
    spec = {key: value for key, value in arguments.items() if key != "fallback"}
    fallback = arguments.get("fallback")
    if "fallback" in arguments and not isinstance(fallback, str):
        return refusal("ui_schema", "Provide a plain-text fallback string or omit it")
    try:
        scope = None if getattr(hub, "local_request", None) is not None else turn_scope(context)
        receipt = await hub.agent_request(
            PATH,
            scope=scope,
            spec=spec,
            **({"fallback": fallback} if fallback is not None else {}),
        )
    except HubClientError as exc:
        if message := exc.detail.get("message"):
            return refusal(exc.code, message, exc.detail.get("refusal"))
        return error_result(exc)
    except (ValueError, RecursionError):
        return refusal("ui_schema", "Use a finite JSON document with valid text")
    surface_id, revision = receipt.get("surface_id"), receipt.get("revision")
    if not isinstance(surface_id, str) or type(revision) is not int:
        return error_result("invalid_response")
    return ok(
        text(json.dumps({"surface_id": surface_id, "revision": revision}, separators=(",", ":")))
    )
