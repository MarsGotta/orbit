"""Kimen contract artifacts installed with the hub and used by orbit-mcp."""

import json
from pathlib import Path

_ARTIFACTS = Path(__file__).with_name("artifacts")
TOOL = json.loads((_ARTIFACTS / "emit-ui.tool.json").read_text(encoding="utf-8"))
COMPONENTS_TOOL = json.loads((_ARTIFACTS / "ui-components.tool.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((_ARTIFACTS / "ui-spec.schema.json").read_text(encoding="utf-8"))
CATALOG_VERSION = SCHEMA["$id"].split("/")[-3]
TOOL_NAME = TOOL["name"]
COMPONENTS_TOOL_NAME = COMPONENTS_TOOL["name"]
UI_TOOL_NAMES = (TOOL_NAME, COMPONENTS_TOOL_NAME)
ACCESS_GROUP = "generated_ui"
CAPABILITY_HEADER = "x-orbit-chat-ui"
TURN_METADATA = "orbit.dev/chat-ui-turn"
TURN_ENV = "ORBIT_MCP_CHAT_UI_TURN"
CODEX_LAUNCH_ENV = "ORBIT_MCP_CODEX_LAUNCH"
CODEX_TURN_METADATA = "x-codex-turn-metadata"
PATH = "/internal/v1/agent/emit-ui"

# The kinds whose calls to `emit_ui` cannot say which turn they are for, and why.
TURN_BINDING_REFUSALS = {
    "hermes": (
        "ui_turn_binding_hermes",
        "In the profile mode Orbit uses, Hermes MCP calls carry neither conversation nor turn identity.",
    ),
}


def draws_in_its_turn(kind: str | None) -> bool:
    """Whether an agent of this kind may draw an interface: the hub grants its
    turn (`turn.TurnGrant`) and its translator offers the tools.

    A kind may unless it is one of those above, or `external`: its turns are
    the mailbox's, which grants none. None is a hub that did not say.
    """
    return kind is not None and kind != "external" and kind not in TURN_BINDING_REFUSALS
