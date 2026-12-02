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
PATH = "/internal/v1/agent/emit-ui"

TURN_BINDING_REFUSALS = {
    "codex": (
        "ui_turn_binding_codex",
        "Codex app-server reuses its MCP process across turns. Use a text answer.",
    ),
    "hermes": (
        "ui_turn_binding_hermes",
        "The Hermes gateway runs MCP by profile without authenticated turn identity. Use a text answer.",
    ),
}
SUPPORTED_AGENTS = frozenset({"openai", "claude-code"})
