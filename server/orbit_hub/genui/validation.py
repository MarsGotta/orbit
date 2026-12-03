"""Bound the literal Kimen tree before validating its generated shape."""

import json
from uuid import uuid4

from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import best_match

from ..errors import HubError
from . import CATALOG_VERSION, SCHEMA

# Keep one form comfortably inside a 512 KiB history page. Count canonical
# UTF-8 bytes of the tool document, including a supplied fallback. Transport
# framing and the enclosing history page have independent bounds.
MAX_UI_BYTES = 16_384
# A form or short results list fits in 64 elements, with room for nested
# labels and containers. This bounds DOM and validation work. Text is byte-bounded.
MAX_UI_NODES = 64
# Twelve levels leave room for a card containing a table with formatted cells
# while bounding the recursive schema and renderer calls. The root is level 1.
MAX_UI_DEPTH = 12
# A turn contributes one message with a surface. This bounds history and live
# output per response while a repeat of the same emission needs no new row.
MAX_UI_SURFACES = 1

_NODE = SCHEMA["$defs"]["node"]
_COMPONENTS = {choice["$ref"].removeprefix("#/$defs/"): choice for choice in _NODE["anyOf"]}
_SECURITY_PROPS = frozenset({"href", "href-field", "command", "commandfor"})


def _node_choice(validator, choices, instance, schema):
    # The generated node branches have disjoint component discriminants.
    # Visiting unrelated branches can validate the same invalid slot many
    # times per level. Keep the ordinary draft validator for every other union.
    if schema is _NODE and isinstance(instance, dict):
        component = instance.get("component")
        if isinstance(component, str) and component in _COMPONENTS:
            yield from validator.descend(instance, _COMPONENTS[component])
            return
    yield from Draft202012Validator.VALIDATORS["anyOf"](validator, choices, instance, schema)


_VALIDATOR = validators.extend(Draft202012Validator, {"anyOf": _node_choice})(SCHEMA)


def validate(spec: dict, fallback: str | None) -> str:
    """Return a plain-text fallback after checking the exact stored document."""
    document = spec if fallback is None else {**spec, "fallback": fallback}
    try:
        size = len(
            json.dumps(
                document, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode()
        )
    except (ValueError, RecursionError):
        raise HubError(
            "ui_schema", "Use a JSON UI document with finite values and valid text", 422
        ) from None
    if size > MAX_UI_BYTES:
        raise HubError(
            "ui_bytes",
            f"Shorten the UI document from {size} to at most {MAX_UI_BYTES} bytes",
            422,
            numbers={"bytes": size, "max_bytes": MAX_UI_BYTES},
        )
    texts = _inspect_tree(spec.get("root"))
    error = best_match(_VALIDATOR.iter_errors(spec))
    if error is not None:
        path = "/" + "/".join(
            str(part).replace("~", "~0").replace("/", "~1") for part in error.absolute_path
        )
        raise HubError(
            "ui_schema",
            f"Correct {path}: the UI document fails the {error.validator} rule",
            422,
            numbers={"path": path, "rule": error.validator},
        )
    return (
        (fallback or "").strip()
        or "\n".join(texts)
        or "The assistant shared an interactive response."
    )


def make_surface(spec: dict, fallback: str | None) -> dict:
    return {
        "id": str(uuid4()),
        "catalog_version": CATALOG_VERSION,
        "revision": 1,
        "spec": spec,
        "fallback": validate(spec, fallback),
    }


def _inspect_tree(root) -> list[str]:
    pending = [(root, "/root", 1)]
    nodes = depth = 0
    deepest = "/root"
    texts = []
    while pending:
        node, path, level = pending.pop()
        if isinstance(node, str):
            if node.strip():
                texts.append(node.strip())
            continue
        if not isinstance(node, dict):
            continue
        nodes += 1
        if level > depth:
            depth, deepest = level, path
        component = node.get("component")
        if "block" in node:
            component = f"block:{node['block']}"
        if isinstance(component, str) and component not in _COMPONENTS:
            # A bounded excerpt names an unknown tag without repeating an
            # arbitrary long input. Catalog tags are all under 80 characters.
            name = component[:80]
            raise HubError(
                "ui_component",
                f"Replace the component {name!r} at {path} with an allowed component",
                422,
                numbers={"path": path, "component": name},
            )
        props = node.get("props")
        if isinstance(props, dict) and (forbidden := _SECURITY_PROPS.intersection(props)):
            name = min(forbidden)
            raise HubError(
                "ui_property",
                f"Remove {name} from {component} at {path}; chat UI cannot open destinations or control dialogs",
                422,
                numbers={"path": path, "component": component or "", "property": name},
            )
        slots = node.get("slots")
        if isinstance(slots, dict):
            for slot, children in reversed(list(slots.items())):
                if isinstance(children, list):
                    pending.extend(
                        (child, f"{path}/slots/{slot}/{index}", level + 1)
                        for index, child in reversed(list(enumerate(children)))
                    )
    if depth > MAX_UI_DEPTH:
        raise HubError(
            "ui_depth",
            f"Flatten the node at {deepest}: depth {depth}, maximum {MAX_UI_DEPTH}, across {nodes} nodes",
            422,
            numbers={"path": deepest, "depth": depth, "max_depth": MAX_UI_DEPTH, "nodes": nodes},
        )
    if nodes > MAX_UI_NODES:
        raise HubError(
            "ui_nodes",
            f"Reduce the UI tree from {nodes} to at most {MAX_UI_NODES} nodes (depth {depth})",
            422,
            numbers={"nodes": nodes, "max_nodes": MAX_UI_NODES, "depth": depth},
        )
    return texts
