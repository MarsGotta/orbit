"""The signed input boundary, driven with a turn held by an invented agent."""

import json
from uuid import uuid4

import pytest
from conftest import bridge_signed, device
from fastapi.testclient import TestClient
from test_agent_access import bridged_hub
from test_openai_assistant import next_event, turn_frames

from orbit_hub.assistant.backend import MessageComplete

PATH = "/internal/v1/agent/emit-ui"
HEADER = {"X-Orbit-Chat-UI": "1"}
SPEC = {"version": 1, "root": {"component": "ki-note", "slots": {"": ["Use bay four."]}}}


def request(http, *, spec=SPEC, scope=None, agent="lyra", signed=True, fallback=None):
    raw = json.dumps(
        {
            "protocol": "orbit_device_bridge_v1",
            "agent_id": agent,
            "scope": scope,
            "spec": spec,
            **({"fallback": fallback} if fallback is not None else {}),
        },
        ensure_ascii=False,
    ).encode()
    return http.post(PATH, content=raw, headers=bridge_signed(raw, path=PATH) if signed else {})


@pytest.fixture
def ui_hub(environment, tmp_path):
    _settings, store, adapter = environment
    config_path = tmp_path / "mcp.toml"
    config_path.write_text("# synthetic")
    entries = [
        {
            "id": "lyra",
            "name": "Lyra",
            "kind": "openai",
            "base_url": "https://model.example/v1",
            "model": "invented-model",
            "orbit_mcp_config": str(config_path),
        },
        {"id": "atlas", "name": "Atlas", "kind": "hermes", "profile": "invented-profile"},
        *[
            {
                "id": kind,
                "name": name,
                "kind": kind,
                "command": [str(tmp_path / kind)],
                "orbit_mcp_config": str(config_path),
            }
            for kind, name in (("claude-code", "Cedar"), ("codex", "Maple"))
        ],
    ]
    app, _ = bridged_hub(environment, tmp_path, entries)
    pair = device(store)
    with TestClient(app, base_url="https://localhost") as http:
        yield http, store, adapter, pair


@pytest.mark.parametrize(
    ("agent", "code", "status"),
    [
        ("lyra", "ui_turn_missing", 409),
        ("claude-code", "ui_turn_missing", 409),
        ("codex", "ui_turn_missing", 409),
        ("atlas", "ui_turn_binding_hermes", 409),
    ],
)
def test_a_signed_call_without_turn_names_the_cause_for_its_kind(ui_hub, agent, code, status):
    http, _, _, _ = ui_hub
    response = request(http, agent=agent)
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


def test_the_private_route_rejects_an_unsigned_call(ui_hub):
    response = request(ui_hub[0], signed=False)
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "unauthorized"


def active_turn(http, adapter, pair):
    runtime = http.app.state.device_bridge.runtimes[pair["device_id"]]
    connection = adapter.connections[-1]
    session_id, turn_id = next(reversed(runtime.turn_ids.items()))
    return runtime, session_id, turn_id, connection


@pytest.fixture
def held_turn(ui_hub, monkeypatch):
    from conftest import FakeConnection

    original = FakeConnection.rpc

    async def hold(self, method, params):
        if method == "prompt.submit":
            return {"status": "streaming"}
        return await original(self, method, params)

    monkeypatch.setattr(FakeConnection, "rpc", hold)
    http, store, adapter, pair = ui_hub
    headers = {"Authorization": f"Bearer {pair['token']}", **HEADER}
    with http.websocket_connect("wss://localhost/v1/ws", headers=headers) as ws:
        assert next_event(ws)["event"] == "ready"
        turn = str(uuid4())
        ws.send_json(
            {
                "v": 1,
                "id": turn,
                "method": "chat.send",
                "params": {"text": "Show bay four.", "agent_id": "lyra"},
            }
        )
        while next_event(ws)["data"].get("status") != "streaming":
            pass
        runtime, session, _, connection = active_turn(http, adapter, pair)
        grant = getattr(runtime, "ui_turns", {}).get(session)
        yield (
            http,
            ws,
            store,
            runtime,
            session,
            grant.scope if grant else None,
            turn,
            connection,
            headers,
        )


def nested(total):
    node = SPEC["root"]
    for _ in range(total - 1):
        node = {"component": "ki-card", "slots": {"": [node]}}
    return {"version": 1, "root": node}


@pytest.mark.parametrize(
    ("spec", "code", "facts"),
    [
        ({"version": 3, "root": SPEC["root"]}, "ui_schema", {"path": "/version"}),
        (
            {"version": 1, "root": {"component": "ki-file-upload"}},
            "ui_component",
            {"path": "/root", "component": "ki-file-upload"},
        ),
        (
            {"version": 1, "root": {"block": "dashboard"}},
            "ui_component",
            {"path": "/root", "component": "block:dashboard"},
        ),
        (
            {
                "version": 1,
                "root": {"component": "ki-button", "props": {"href": "https://example.test/"}},
            },
            "ui_property",
            {"path": "/root", "component": "ki-button", "property": "href"},
        ),
        (nested(13), "ui_depth", {"depth": 13, "max_depth": 12, "nodes": 13}),
        (
            {"version": 1, "root": {"component": "ki-card", "slots": {"": [SPEC["root"]] * 64}}},
            "ui_nodes",
            {"nodes": 65, "max_nodes": 64, "depth": 2},
        ),
    ],
)
def test_shape_and_budget_refusals_are_repairable(held_turn, spec, code, facts):
    http, _, _, _, _, scope, _, _, _ = held_turn
    reply = request(http, scope=scope, spec=spec)
    assert reply.json().get("code") == code, reply.text
    for name, value in facts.items():
        assert reply.json()["refusal"][name] == value
    assert request(http, scope=scope).status_code == 200


def test_serialized_size_counts_utf8_and_the_fallback(held_turn):
    http, _, _, _, _, scope, _, _, _ = held_turn
    fallback = "é" * 8192
    reply = request(http, scope=scope, fallback=fallback)
    size = len(
        json.dumps(
            {**SPEC, "fallback": fallback}, ensure_ascii=False, separators=(",", ":")
        ).encode()
    )
    assert reply.json().get("code") == "ui_bytes", reply.text
    assert reply.json()["refusal"]["bytes"] == size
    assert reply.json()["refusal"]["max_bytes"] == 16384


def test_repeated_delivery_gets_the_same_receipt_and_one_encrypted_message(held_turn):
    http, ws, store, _, session, scope, turn, connection, headers = held_turn
    first = request(http, scope=scope)
    assert first.status_code == 200, first.text
    assert first.json() == request(http, scope=scope).json()
    other = request(http, scope=scope, fallback="Use bay five.")
    assert other.json()["code"] == "ui_surfaces", other.text
    assert other.json()["refusal"]["surfaces"] == 2
    assert other.json()["refusal"]["max_surfaces"] == 1
    http.portal.call(
        connection.on_event, MessageComplete(next(iter(connection.live_sessions)), "", "completed")
    )
    events = turn_frames(ws, turn)
    assert [frame["event"] for frame in events].count("chat.ui") == 1
    assert events[-1]["data"]["text"] == "Use bay four."
    assert request(http, scope=scope).json()["code"] == "ui_turn_closed"
    path = f"/v1/sessions/{session}/messages"
    messages = http.get(path, headers=headers).json()["messages"]
    assert messages[-1]["ui"]["id"] == first.json()["surface_id"]
    assert len(messages) == 2
    with store.reading() as db:
        sealed = db.execute("SELECT ui FROM messages WHERE role='assistant'").fetchone()[0]
    assert b"Use bay four." not in sealed and b"ki-note" not in sealed


def test_a_turn_capability_cannot_cross_the_agent_or_conversation(held_turn):
    http, _, _, _, _, scope, _, _, _ = held_turn
    mismatch = request(http, scope=scope, agent="claude-code")
    assert mismatch.json().get("code") == "ui_turn_scope", mismatch.text
    moved = {**scope, "session_id": str(uuid4())}
    assert request(http, scope=moved).json()["code"] == "ui_turn_scope"
    assert request(http, scope=scope).status_code == 200


def test_expired_capability_names_its_lifetime(held_turn, monkeypatch):
    http, _, _, runtime, session, scope, _, _, _ = held_turn
    deadline = runtime.ui_turns[session].deadline
    monkeypatch.setattr("orbit_hub.genui.route.monotonic", lambda: deadline)
    reply = request(http, scope=scope)
    assert reply.json()["code"] == "ui_turn_expired"
    assert reply.json()["refusal"]["ttl_seconds"] == 600


def test_a_completed_surface_remains_in_its_message_with_final_text(held_turn):
    http, ws, _, _, session, scope, turn, connection, headers = held_turn
    assert request(http, scope=scope, fallback="Bay four is reserved.").status_code == 200
    path = f"/v1/sessions/{session}/messages"
    before = http.get(path, headers=headers).json()["messages"][-1]
    assert before["text"] == "Bay four is reserved."
    http.portal.call(
        connection.on_event,
        MessageComplete(
            next(iter(connection.live_sessions)), "The schedule is ready.", "completed"
        ),
    )
    assert turn_frames(ws, turn)[-1]["data"]["text"] == (
        "The schedule is ready.\n\nBay four is reserved."
    )
    after = http.get(path, headers=headers).json()["messages"]
    assert len(after) == 2
    assert after[-1]["id"] == before["id"] and after[-1]["ui"] == before["ui"]


def test_translator_discovers_only_supported_agents_and_checks_the_access_group(ui_hub):
    from dataclasses import replace

    import httpx
    from conftest import BRIDGE_KEY, BRIDGE_KEY_ID, BRIDGE_NOW_MS
    from support_orbit_mcp import text_of

    from orbit_mcp.config import Config, Credentials
    from orbit_mcp.hub import HubClient
    from orbit_mcp.server import build_server

    http, _, _, pair = ui_hub
    config = Config("https://localhost", Credentials(BRIDGE_KEY_ID, BRIDGE_KEY), None, "Mac", {})

    async def tools(agent):
        settings = replace(config, agent_id=agent)

        def client_factory(**kwargs):
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=http.app), **kwargs)

        client = HubClient(settings, client_factory=client_factory, clock=lambda: BRIDGE_NOW_MS)
        server = build_server(settings, client)
        listed = {tool.name: tool for tool in await server.list_tools()}
        result = await server.call_tool("emit_ui", SPEC)
        return listed, text_of(result)

    for agent, cause in (
        ("lyra", "ui_turn_missing"),
        ("claude-code", "ui_turn_missing"),
        ("codex", "ui_turn_missing"),
        ("atlas", "ui_turn_binding_hermes"),
    ):
        listing, refusal = http.portal.call(tools, agent)
        assert ("emit_ui" in listing) == (agent in {"lyra", "claude-code", "codex"})
        assert ("ui_components" in listing) == (agent in {"lyra", "claude-code", "codex"})
        if "emit_ui" in listing:
            assert listing["emit_ui"].input_schema["$schema"].endswith("2020-12/schema")
        assert refusal.startswith(f"{cause}:")
    old_groups = dict.fromkeys(
        ("screen", "control", "calendar", "meetings", "files", "notes"), True
    )
    auth = {"Authorization": f"Bearer {pair['token']}"}
    path = "/v1/agents/lyra/access"
    assert http.put(
        path, headers=auth, json={"groups": {**old_groups, "generated_ui": False}}
    ).is_success
    assert http.put(path, headers=auth, json={"groups": old_groups}).is_success
    listing, refusal = http.portal.call(tools, "lyra")
    assert "emit_ui" not in listing
    assert refusal.startswith("agent_access_disabled:")
    assert request(http).json()["code"] == "agent_access_disabled"


def test_the_private_envelope_has_its_own_streamed_size_limit(held_turn):
    http, _, _, _, _, scope, _, _, _ = held_turn
    reply = request(http, scope=scope, fallback="a" * 34_000)
    assert reply.json()["code"] == "ui_request_bytes"
    assert reply.json()["refusal"]["max_bytes"] == 33792
    assert reply.json()["refusal"]["bytes"] > 34_000


def test_a_deep_invalid_child_names_its_own_property(held_turn):
    http, _, _, _, _, scope, _, _, _ = held_turn
    root = {"component": "ki-note", "props": {"tone": "invented-tone"}}
    for _ in range(11):
        root = {"component": "ki-card", "slots": {"": [root]}}
    reply = request(http, scope=scope, spec={"version": 1, "root": root}).json()
    assert reply["code"] == "ui_schema"
    assert reply["refusal"]["rule"] == "enum"
    assert reply["refusal"]["path"] == "/root" + "/slots//0" * 11 + "/props/tone"


def test_claude_sdk_passes_the_grant_only_in_the_current_turn_mcp_environment(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    from orbit_hub.assistant.agent_config import NO_INSTRUCTIONS
    from orbit_hub.assistant.claude_sdk import ClaudeProcess
    from orbit_hub.genui import TURN_ENV
    from orbit_hub.genui.turn import TurnGrant, current_grant
    from orbit_mcp.tools.generated_ui import turn_scope

    backend = SimpleNamespace(
        settings=SimpleNamespace(command=["/invented/claude"]),
        workspaces=SimpleNamespace(current=lambda: Path("/invented/workspace")),
        environment=dict,
        instructions=lambda: NO_INSTRUCTIONS,
        selected_model=lambda: None,
        mcp_server=lambda: {"env": {"ORBIT_MCP_AGENT": "cedar"}},
    )
    process = ClaudeProcess(backend, SimpleNamespace(emit=None, device="mac-cedar"), None)
    grants = [
        TurnGrant.issue("cedar", str(uuid4()), str(uuid4()), str(uuid4()), message)
        for message in (11, 12)
    ]
    for grant in grants:
        token = current_grant.set(grant)
        try:
            env = process.options().mcp_servers["orbit"]["env"]
            assert json.loads(env[TURN_ENV]) == grant.scope
            assert TURN_ENV not in process.options().env
            with monkeypatch.context() as environment:
                environment.setenv(TURN_ENV, env[TURN_ENV])
                assert turn_scope(None) == grant.scope
        finally:
            current_grant.reset(token)
    assert TURN_ENV not in process.options().mcp_servers["orbit"]["env"]
    assert turn_scope(None) is None


def test_two_live_conversations_of_the_same_agent_cannot_swap_grants(held_turn):
    http, ws, _, runtime, _, first, _, _, _ = held_turn
    turn = str(uuid4())
    ws.send_json(
        {
            "v": 1,
            "id": turn,
            "method": "chat.send",
            "params": {"text": "Show bay six.", "agent_id": "lyra"},
        }
    )
    while True:
        frame = next_event(ws)
        assert frame["event"] != "error", frame
        if frame["id"] == turn and frame["data"].get("status") == "streaming":
            break
    second = runtime.ui_turns[frame["data"]["session_id"]].scope
    swapped = {**second, "capability": first["capability"]}
    assert request(http, scope=swapped).json()["code"] == "ui_turn_scope"
    assert (
        request(http, scope={**first, "device_id": str(uuid4())}).json()["code"] == "ui_turn_scope"
    )
    first_receipt = request(http, scope=first)
    second_receipt = request(http, scope=second, fallback="Use bay six.")
    assert first_receipt.is_success and second_receipt.is_success
    assert first_receipt.json()["surface_id"] != second_receipt.json()["surface_id"]


def test_reopening_a_database_without_ui_columns_preserves_existing_messages(environment):
    import sqlite3

    from orbit_hub.storage import Store

    settings, store, _ = environment
    pair = device(store)
    session = store.chat.create_session(pair["device_id"], "lyra", "live", "stored", "epoch", 1000)
    store.chat.append_message(session, "assistant", "The old plan is ready.", now_ms=1000)
    old = store.chat.session_messages(None, session, None, 10)
    store.close()
    with sqlite3.connect(settings.data_dir / "hub.sqlite3") as db:
        db.execute("DROP INDEX messages_ui_turn")
        db.execute("ALTER TABLE messages DROP COLUMN ui")
        db.execute("ALTER TABLE messages DROP COLUMN ui_turn")
    reopened = Store(settings.data_dir, settings.key_file)
    try:
        assert reopened.chat.session_messages(None, session, None, 10, True) == old
        with reopened.reading() as db:
            assert db.execute("SELECT ui_turn, ui FROM messages").fetchone()[:] == (None, None)
    finally:
        reopened.close()


@pytest.fixture
def ui_translator(ui_hub):
    import httpx
    from conftest import BRIDGE_KEY, BRIDGE_KEY_ID, BRIDGE_NOW_MS

    from orbit_mcp.config import Config, Credentials
    from orbit_mcp.hub import HubClient
    from orbit_mcp.server import build_server

    http, _, _, _ = ui_hub
    config = Config(
        "https://localhost",
        Credentials(BRIDGE_KEY_ID, BRIDGE_KEY),
        None,
        "Mac",
        {},
        agent_id="lyra",
    )

    def client_factory(**kwargs):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=http.app), **kwargs)

    return build_server(
        config, HubClient(config, client_factory=client_factory, clock=lambda: BRIDGE_NOW_MS)
    )


def test_announcement_only_carries_a_small_generic_schema(ui_hub, ui_translator):
    http, _, _, _ = ui_hub
    listing = {tool.name: tool for tool in http.portal.call(ui_translator.list_tools)}
    schema = listing["emit_ui"].input_schema
    assert len(json.dumps(schema, separators=(",", ":")).encode()) <= 4096
    assert "ui_components" in listing["emit_ui"].description
    assert listing["ui_components"].annotations.read_only_hint is True
    node = schema["$defs"]["node"]
    assert "ki-card" in node["properties"]["component"]["enum"]
    assert "ki-file-upload" not in node["properties"]["component"]["enum"]


def test_tool_listing_guides_the_choice_without_announcing_the_full_guide(ui_hub, ui_translator):
    http, _, _, _ = ui_hub
    listing = {tool.name: tool for tool in http.portal.call(ui_translator.list_tools)}
    description = listing["emit_ui"].description
    # One short paragraph is sent every turn; the detailed guide stays on demand.
    assert len(description.encode()) <= 240
    assert "plain text" in description.lower()
    assert "choice" in description.lower()
    assert "ui_components" in description


def test_component_lookup_explains_action_turns_and_repairs(ui_hub, ui_translator):
    http, _, _, _ = ui_hub
    result = http.portal.call(ui_translator.call_tool, "ui_components", {"names": ["ki-button"]})
    assert not result.is_error, result.content
    payload = json.loads(result.content[0].text)
    guide = payload["guidance"]
    assert all(
        phrase in guide
        for phrase in (
            "top-level actions",
            "collect",
            "new user turn in the same conversation",
            'UI action "choose_bay" on surface <id>: {"bay":"Four"}',
            "path and rule",
            "measured and maximum",
            "native approval",
        )
    )
    assert payload["limits"] == {
        "bytes": 16384,
        "nodes": 64,
        "depth": 12,
        "surfaces": 1,
        "action_bytes": 4096,
    }
    assert "a named action fires on click" in payload["components"]["ki-button"]["guide"]


def test_component_lookup_returns_contracts_and_valid_examples(ui_hub, ui_translator):
    http, _, _, _ = ui_hub
    result = http.portal.call(
        ui_translator.call_tool, "ui_components", {"names": ["ki-input", "ki-button", "ki-chart"]}
    )
    assert not result.is_error, result.content
    payload = json.loads(result.content[0].text)
    contracts = payload["components"]
    assert set(contracts) == {"ki-input", "ki-button", "ki-chart"}
    assert "label" in contracts["ki-input"]["schema"]["properties"]["props"]["required"]
    assert "ki-change" in contracts["ki-button"]["guide"]
    assert "" in contracts["ki-button"]["schema"]["properties"]["slots"]["properties"]
    assert {variant["type"] for variant in contracts["ki-chart"]["chart_props"]["variants"]} >= {
        "bar",
        "line",
    }
    assert payload["limits"]["bytes"] == 16384
    from orbit_hub.genui.validation import validate

    for name, contract in contracts.items():
        spec = contract["example"]
        assert spec["root"]["component"] == name
        assert validate(spec, None)


@pytest.mark.parametrize(
    ("names", "code", "facts"),
    [
        (["ki-file-upload"], "ui_component", ("ki-file-upload",)),
        (["ki-card"] * 5, "ui_components_count", ("5", "4")),
        ([], "ui_components_count", ("0", "1")),
    ],
)
def test_lookup_refuses_unknown_components_and_counts(ui_hub, ui_translator, names, code, facts):
    http, _, _, _ = ui_hub
    result = http.portal.call(ui_translator.call_tool, "ui_components", {"names": names})
    assert result.is_error
    assert result.content[0].text.startswith(f"{code}:")
    for fact in facts:
        assert fact in result.content[0].text


def test_disabling_access_hides_and_refuses_lookup_on_the_same_translator(ui_hub, ui_translator):
    http, _, _, pair = ui_hub
    assert "ui_components" in {tool.name for tool in http.portal.call(ui_translator.list_tools)}
    path = "/v1/agents/lyra/access"
    groups = dict.fromkeys(("screen", "control", "calendar", "meetings", "files", "notes"), True)
    auth = {"Authorization": f"Bearer {pair['token']}"}
    assert http.put(
        path, headers=auth, json={"groups": {**groups, "generated_ui": False}}
    ).is_success
    result = http.portal.call(ui_translator.call_tool, "ui_components", {"names": ["ki-card"]})
    assert result.is_error and result.content[0].text.startswith("agent_access_disabled:")
    assert "ui_components" not in {tool.name for tool in http.portal.call(ui_translator.list_tools)}


def test_lookup_and_specific_rejection_let_the_agent_repair_a_surface(held_turn, ui_translator):
    http, _, _, _, _, scope, _, _, _ = held_turn
    bad = {"version": 1, "root": {"component": "ki-note", "props": {"tone": "invented-tone"}}}
    reply = request(http, scope=scope, spec=bad)
    assert reply.json()["refusal"]["path"] == "/root/props/tone"
    assert reply.json()["refusal"]["rule"] == "enum"
    result = http.portal.call(ui_translator.call_tool, "ui_components", {"names": ["ki-note"]})
    assert not result.is_error, result.content
    note = json.loads(result.content[0].text)["components"]["ki-note"]
    assert "info" in note["schema"]["properties"]["props"]["properties"]["tone"]["enum"]
    bad["root"]["props"]["tone"] = "info"
    assert request(http, scope=scope, spec=bad).is_success


def test_lookup_rejects_an_oversized_response_and_can_be_split(ui_hub, ui_translator):
    http, _, _, _ = ui_hub
    names = ["ki-chart", "ki-input", "ki-textarea", "ki-number-input"]
    result = http.portal.call(ui_translator.call_tool, "ui_components", {"names": names})
    assert result.is_error and result.content[0].text.startswith("ui_components_bytes:")
    facts = result.structured_content
    assert facts["bytes"] > facts["max_bytes"] == 32768
    assert str(facts["bytes"]) in result.content[0].text
    for part in (names[:1], names[1:]):
        split = http.portal.call(ui_translator.call_tool, "ui_components", {"names": part})
        assert not split.is_error
        assert len(split.content[0].text.encode()) <= facts["max_bytes"]
