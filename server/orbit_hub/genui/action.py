"""Only the named node of a stored surface authorizes a submitted action."""

import json
import math

from ..errors import HubError
from ..protocol import UiActionParams

# Four KiB of compact UTF-8 fits a short form's fields plus surface identity.
# It bounds the queued parameters, stored action and extra prompt context.
# The WebSocket envelope and the generated surface have separate ceilings.
MAX_UI_ACTION_BYTES = 4096


def _nodes(node: dict, path: str = "root"):
    yield path, node
    for slot, children in node.get("slots", {}).items():
        for index, child in enumerate(children):
            if isinstance(child, dict):
                yield from _nodes(child, f"{path}.slots.{slot}[{index}]")


def _node(spec: dict, action: UiActionParams) -> dict:
    match = [
        node
        for path, node in _nodes(spec["root"])
        if (node.get("id") == action.node_id if action.node_id else path == action.path)
    ]
    if len(match) != 1:
        raise HubError(
            "ui_action_unbound",
            "The action's control could not be identified",
            numbers={"matches": len(match)},
        )
    node = match[0]
    binding = node.get("action")
    if action.action not in (binding.values() if isinstance(binding, dict) else (binding,)):
        raise HubError("ui_action_unbound", "The control does not offer that action")
    return node


def validate(surface: dict | None, action: UiActionParams) -> str:
    """Return canonical collected JSON without echoing any content in refusals."""
    if surface is None or surface["id"] != action.surface_id:
        raise HubError("ui_action_surface", "The selected message does not hold that surface")
    revision = surface["revision"]
    if revision != action.revision:
        raise HubError(
            "ui_action_revision",
            "The interface has changed; use its current revision",
            numbers={"revision": action.revision, "current_revision": revision},
        )
    spec = surface["spec"]
    if action.action not in spec.get("actions", ()):
        raise HubError("ui_action_undeclared", "The surface does not declare that action")
    expected = _node(spec, action).get("collect", {}).keys()
    sent = action.values.keys()
    missing, extra = len(expected - sent), len(sent - expected)
    if missing or extra:
        raise HubError(
            "ui_action_fields",
            "Send exactly the fields collected by the control",
            numbers={"missing": missing, "extra": extra},
        )
    invalid = sum(not _scalar(value) for value in action.values.values())
    if invalid:
        raise HubError(
            "ui_action_value_type",
            "Collected values must be text, finite numbers or booleans",
            numbers={"invalid": invalid},
        )
    encoded = json.dumps(
        action.model_dump(exclude_none=True), ensure_ascii=False, separators=(",", ":")
    ).encode()
    size = len(encoded)
    if size > MAX_UI_ACTION_BYTES:
        raise HubError(
            "ui_action_bytes",
            "The submission exceeds the action byte limit",
            numbers={"bytes": size, "max_bytes": MAX_UI_ACTION_BYTES},
        )
    return json.dumps(action.values, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _scalar(value: object) -> bool:
    return (
        type(value) in (bool, int)
        or (type(value) is str and not _invalid_utf8(value))
        or (type(value) is float and math.isfinite(value))
    )


def _invalid_utf8(value: object) -> bool:
    return isinstance(value, str) and any("\ud800" <= char <= "\udfff" for char in value)
