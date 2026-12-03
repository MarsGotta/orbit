"""Vendor doubles at the wire boundary of a hub serving a simulated Mac."""

import asyncio
import json
import sys
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from conftest import FakeConnection, device
from support_client_e2e import DAEMON_E2E_TIMEOUT_SECONDS, tcp_server
from support_official_tools import GENUI_FALLBACK, GENUI_PROMPT, GENUI_SPEC, try_emit_ui
from support_orbit_mcp import BRIDGE_KEY, BRIDGE_KEY_ID, write_key, write_mcp_config
from test_generated_ui import HEADER
from test_official_assistants import tool
from websockets.asyncio.client import connect

from orbit_hub.app import create_app
from orbit_hub.assistant.agent_kinds import KINDS
from orbit_hub.genui import PATH, route
from orbit_hub.genui.turn import UI_TURN_TTL_SECONDS
from orbit_mcp.config import Config
from orbit_mcp.hub import HubClient, HubClientError

AGENT = "alder"


@pytest.fixture
def agent_ui_hub(request, environment, tmp_path, monkeypatch):
    kind = request.param
    settings, store, hermes = environment
    record = tmp_path / "bay-turns.jsonl"
    monkeypatch.setenv("ORBIT_TOOL_RECORD", str(record))
    bridge_key = write_key(tmp_path, "device-bridge.key", BRIDGE_KEY)
    mcp_config = tmp_path / "mcp.toml"
    agent = {"id": AGENT, "name": "Alder", "kind": kind}
    if kind == "hermes":
        agent["profile"] = "invented-bay-profile"
        monkeypatch.setitem(KINDS, kind, replace(KINDS[kind], backend=lambda *args: hermes))
        original_rpc = FakeConnection.rpc

        async def rpc(self, method, params):
            if method == "prompt.submit" and GENUI_PROMPT in params["text"]:
                await try_emit_ui(
                    {
                        "command": sys.executable,
                        "args": ["-m", "orbit_mcp.cli"],
                        "env": {"ORBIT_MCP_CONFIG": str(mcp_config), "ORBIT_MCP_AGENT": AGENT},
                    }
                )
            return await original_rpc(self, method, params)

        monkeypatch.setattr(FakeConnection, "rpc", rpc)
    else:
        agent.update(
            command=[str(tool(tmp_path))],
            env=["ORBIT_TOOL_RECORD"],
            orbit_mcp_config=str(mcp_config),
        )
    settings = replace(
        settings,
        agents=(agent,),
        allow_insecure_localhost=True,
        allowed_hosts=("127.0.0.1",),
        device_bridge={"key_id": BRIDGE_KEY_ID, "credential_file": str(bridge_key)},
    )
    app = create_app(settings, store=store, speech=hermes)
    return kind, app, store, device(store), hermes, record


async def turn(mac, method, expected_status, **params):
    submission = str(uuid4())
    await mac.send(json.dumps({"v": 1, "id": submission, "method": method, "params": params}))
    frames = []
    async with asyncio.timeout(DAEMON_E2E_TIMEOUT_SECONDS):
        while True:
            frame = json.loads(await mac.recv())
            if frame["id"] != submission:
                continue
            assert frame["event"] != "error", frame
            frames.append(frame)
            if frame["event"] == "chat.completed":
                assert frame["data"]["status"] == expected_status, frame
                return submission, frames


def stored_surface(store, session):
    user = store.chat.append_message(session, "user", "Which bay is available?", now_ms=1000)
    surface_id = str(uuid4())
    row, _, _ = store.chat.emit_ui(
        session,
        user,
        {
            "id": surface_id,
            "catalog_version": "1.12.0",
            "revision": 1,
            "fallback": GENUI_FALLBACK,
            "spec": GENUI_SPEC,
        },
        1001,
    )
    return {"session_id": session, "message_id": row, "surface_id": surface_id, "revision": 1}


def received_prompts(kind, records, hermes):
    if kind == "claude-code":
        return [
            (msg["session_id"], msg["message"]["content"][-1]["text"])
            for record in records
            if (msg := record.get("user_message"))
        ]
    if kind == "codex":
        return [
            (params["threadId"], params["input"][-1]["text"])
            for record in records
            if record.get("method") == "turn/start" and (params := record["params"])
        ]
    return [
        (params["session_id"], params["text"])
        for connection in hermes.connections
        for method, params in connection.calls
        if method == "prompt.submit"
    ]


@pytest.mark.parametrize(
    ("agent_ui_hub", "refusal"),
    [
        ("claude-code", None),
        ("codex", None),
        ("hermes", "ui_turn_binding_hermes"),
    ],
    indirect=["agent_ui_hub"],
    ids=["claude", "codex", "hermes"],
)
async def test_mac_action_reaches_the_vendor_after_the_emission_attempt(agent_ui_hub, refusal):
    kind, app, store, pair, hermes, record = agent_ui_hub
    expected_status = "success" if kind == "hermes" else "completed"
    auth = {"Authorization": f"Bearer {pair['token']}", **HEADER}
    async with tcp_server(app) as url:
        write_mcp_config(record.parent, url, bridge_key_file=record.parent / "device-bridge.key")
        async with (
            httpx.AsyncClient(base_url=url, headers=auth) as http,
            connect(url.replace("http", "ws", 1) + "/v1/ws", additional_headers=auth) as mac,
        ):
            async with asyncio.timeout(DAEMON_E2E_TIMEOUT_SECONDS):
                assert json.loads(await mac.recv())["data"]["chat_ui"] is True
            _, frames = await turn(
                mac, "chat.send", expected_status, agent_id=AGENT, text=GENUI_PROMPT
            )
            session = frames[-1]["data"]["session_id"]
            notices = [frame["data"] for frame in frames if frame["event"] == "chat.ui"]
            records = [json.loads(line) for line in record.read_text().splitlines()]
            [result] = [row["mcp_result"] for row in records if "mcp_result" in row]
            if refusal:
                assert result["is_error"] and result["content"][0]["text"].startswith(f"{refusal}:")
                assert "neither conversation nor turn identity" in result["content"][0]["text"]
                assert not notices
                # This agent cannot emit. Give its conversation a different,
                # already stored reply, and read it through the Mac's history API.
                notice = stored_surface(store, session)
            else:
                assert not result["is_error"], result
                [notice] = notices
                assert json.loads(result["content"][0]["text"]) == {
                    "surface_id": notice["surface_id"],
                    "revision": notice["revision"],
                }
            path = f"/v1/sessions/{session}/messages"
            rows = (await http.get(path)).raise_for_status().json()["messages"]
            [reply] = [row for row in rows if str(row["id"]) == str(notice["message_id"])]
            surface = reply["ui"]
            assert surface["spec"] == GENUI_SPEC and surface["fallback"] == GENUI_FALLBACK
            assert (
                surface["id"] == notice["surface_id"] and surface["revision"] == notice["revision"]
            )
            values = {
                "message_id": str(reply["id"]),
                "surface_id": surface["id"],
                "revision": surface["revision"],
                "action": "choose_bay",
                "node_id": "choose",
                "values": {"bay": "Four"},
            }
            submission, frames = await turn(
                mac, "chat.ui.action", expected_status, session_id=session, **values
            )
            [receipt] = [
                frame["data"] for frame in frames if frame["event"] == "chat.ui.action.accepted"
            ]
            rows = (await http.get(path)).raise_for_status().json()["messages"]
            [user] = [row for row in rows if row.get("client_id") == submission]
            assert receipt == {"session_id": session, "message_id": str(user["id"])}
            assert user["ui_action"] == values and user["role"] == "user"
    records = [json.loads(line) for line in record.read_text().splitlines()]
    if kind == "codex":
        [start] = [row["params"] for row in records if row.get("method") == "thread/start"]
        orbit = start["config"]["mcp_servers"]["orbit"]
        assert start["approvalPolicy"] == "untrusted"
        assert "default_tools_approval_mode" not in orbit
        assert orbit.get("tools") == {
            "emit_ui": {"approval_mode": "approve"},
            "ui_components": {"approval_mode": "approve"},
        }
        assert all(
            set(row["params"]) == {"threadId", "input"}
            for row in records
            if row.get("method") == "turn/start"
        )
    (original_session, original), (action_session, action) = received_prompts(kind, records, hermes)
    assert GENUI_PROMPT in original
    assert action_session == original_session
    assert action.splitlines()[-1] == (
        f'UI action "choose_bay" on surface {surface["id"]}: {{"bay":"Four"}}'
    )


@pytest.mark.parametrize("agent_ui_hub", ["codex"], indirect=True)
async def test_two_live_codex_conversations_reject_crossed_and_completed_turns(
    agent_ui_hub, monkeypatch
):
    _, app, _, pair, _, record = agent_ui_hub
    arrived = []
    checked = asyncio.Event()
    emit_ui = route._emit

    async def hold_both(service, agent, request):
        if len(arrived) < 2:
            arrived.append(request.scope)
            if len(arrived) == 2:
                await reject_crossing()
                checked.set()
            else:
                async with asyncio.timeout(DAEMON_E2E_TIMEOUT_SECONDS):
                    await checked.wait()
        return await emit_ui(service, agent, request)

    async def reject_crossing():
        first, second = arrived
        assert first.thread_id != second.thread_id and first.turn_id != second.turn_id
        client = codex_bridge(record)
        for crossed in (
            first.model_copy(update={"turn_id": second.turn_id}),
            first.model_copy(update={"launch": second.launch}),
        ):
            with pytest.raises(HubClientError) as denied:
                await client.agent_request(PATH, scope=crossed.model_dump(), spec=GENUI_SPEC)
            assert denied.value.code == "ui_turn_scope"
        with monkeypatch.context() as clock:
            elapsed = route.monotonic() + UI_TURN_TTL_SECONDS
            clock.setattr(route, "monotonic", lambda: elapsed)
            with pytest.raises(HubClientError) as denied:
                await client.agent_request(PATH, scope=first.model_dump(), spec=GENUI_SPEC)
            assert denied.value.code == "ui_turn_expired"

    monkeypatch.setattr(route, "_emit", hold_both)
    auth = {"Authorization": f"Bearer {pair['token']}", **HEADER}
    async with tcp_server(app) as url:
        write_mcp_config(record.parent, url, bridge_key_file=record.parent / "device-bridge.key")
        replies = await asyncio.gather(*(receive_codex_surface(url, auth) for _ in range(2)))
        assert len({notice["session_id"] for notice in replies}) == 2
        assert len({notice["surface_id"] for notice in replies}) == 2
        assert checked.is_set()
        async with httpx.AsyncClient(base_url=url, headers=auth) as http:
            for notice in replies:
                path = f"/v1/sessions/{notice['session_id']}/messages"
                rows = (await http.get(path)).raise_for_status().json()["messages"]
                assert [row["ui"]["id"] for row in rows if row.get("ui")] == [notice["surface_id"]]
        client = codex_bridge(record)
        for scope in arrived:
            with pytest.raises(HubClientError) as denied:
                await client.agent_request(PATH, scope=scope.model_dump(), spec=GENUI_SPEC)
            assert denied.value.code == "ui_turn_closed"


def codex_bridge(record):
    # Use the agent-scoped key the hub provisioned for its translator.
    records = [json.loads(line) for line in record.read_text().splitlines()]
    start = next(row["params"] for row in records if row.get("method") == "thread/start")
    config = Config.load(start["config"]["mcp_servers"]["orbit"]["env"]["ORBIT_MCP_CONFIG"])
    return HubClient(replace(config, agent_id=AGENT))


async def receive_codex_surface(url, auth):
    async with connect(url.replace("http", "ws", 1) + "/v1/ws", additional_headers=auth) as mac:
        async with asyncio.timeout(DAEMON_E2E_TIMEOUT_SECONDS):
            assert json.loads(await mac.recv())["data"]["chat_ui"] is True
        submission, frames = await turn(
            mac, "chat.send", "completed", agent_id=AGENT, text=GENUI_PROMPT
        )
        [notice] = [frame["data"] for frame in frames if frame["event"] == "chat.ui"]
        assert notice["session_id"] == frames[-1]["data"]["session_id"]
        assert all(frame["id"] == submission for frame in frames)
        return notice
