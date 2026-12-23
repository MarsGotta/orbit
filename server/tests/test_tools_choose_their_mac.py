"""Which Mac an Orbit tool uses, and how its result says so.

The rule is the same for every kind of agent: without `device`, the Mac the
person writes from (the Mac of the turn); another Mac only when the call names
it and it is one of this hub's paired Macs. A named Mac that is not connected
is refused with its name, when it was last seen and the Macs connected now.
Every result of a tool that reaches a Mac ends with the Mac it came from.

Against the loopback hub of `support_orbit_mcp` (real signatures) and, for
the action journal, the real hub app. Every Mac here is invented.
"""

# ruff: noqa: F811

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from uuid import uuid4

import httpx
from conftest import BRIDGE_KEY, BRIDGE_KEY_ID, BRIDGE_NOW_MS, bridge_body, device
from support_app import client
from support_client_e2e import tcp_server
from support_orbit_mcp import (
    DEFAULT_DEVICE,
    DEVICES,
    OTHER_DEVICE,
    FakeHub,
    hub_rejected,
    text_of,
    write_mcp_config,
)
from test_external_agent_tools import claimed, tool_agent, tool_call  # noqa: F401
from test_external_agents import headers, receive

from orbit_mcp.config import Config
from orbit_mcp.hub import HubClient
from orbit_mcp.server import build_server


def both_connected(*, active=DEFAULT_DEVICE):
    """Two connected Macs; `active` has a turn in progress."""
    return [
        {
            "id": DEVICES[name],
            "name": name,
            "paired_at": 1_000.0,
            "connected": True,
            "last_seen": time.time(),
            **({"assistant_turn_active": True} if name == active else {}),
        }
        for name in (DEFAULT_DEVICE, OTHER_DEVICE)
    ]


async def turn_server(tmp_path, monkeypatch, hub, turn_device):
    """orbit-mcp as the hub starts it for one Mac's conversations."""
    monkeypatch.setenv("ORBIT_MCP_CONFIG", str(write_mcp_config(tmp_path, hub.url, devices={})))
    monkeypatch.setenv("ORBIT_MCP_DEVICE", turn_device)
    config = Config.from_env()
    return build_server(config, HubClient(config))


async def test_a_tool_without_device_uses_the_mac_of_the_turn(tmp_path, monkeypatch):
    # The other Mac has a turn in progress too: the turn's Mac still wins,
    # also after the translator reads its file again.
    hub = FakeHub(devices=both_connected(active=DEFAULT_DEVICE))
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[OTHER_DEVICE])
        result = await server.call_tool("orbit_windows", {})
        written = tmp_path / "mcp.toml"
        written.write_text(written.read_text() + "\n")
        os.utime(written, ns=(1, 1))
        again = await server.call_tool("orbit_windows", {})

    assert not result.is_error, text_of(result)
    assert [request["device_id"] for request in hub.device_requests] == [DEVICES[OTHER_DEVICE]] * 2
    assert result.content[-1].text == f"From the Mac «{OTHER_DEVICE}»."
    assert again.content[-1].text == f"From the Mac «{OTHER_DEVICE}»."


async def test_a_named_connected_mac_is_used_and_named(tmp_path, monkeypatch):
    hub = FakeHub(devices=both_connected())
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[OTHER_DEVICE])
        result = await server.call_tool("orbit_selected_text", {"device": DEFAULT_DEVICE})

    assert not result.is_error, text_of(result)
    assert hub.device_requests[0]["device_id"] == DEVICES[DEFAULT_DEVICE]
    assert result.content[-1].text == f"From the Mac «{DEFAULT_DEVICE}»."


async def test_a_named_mac_that_is_not_connected_says_which_ones_are(tmp_path, monkeypatch):
    seen = time.time() - 300
    devices = both_connected()
    devices[1] = {**devices[1], "connected": False, "last_seen": seen}
    hub = FakeHub(devices=devices, device_replies=[hub_rejected(404, "device_unavailable")])
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[DEFAULT_DEVICE])
        result = await server.call_tool("orbit_files_list", {"device": OTHER_DEVICE})

    assert result.is_error
    said = text_of(result)
    assert said.startswith("device_unavailable: The Mac is not connected to Orbit.")
    assert f"{OTHER_DEVICE} was last seen 5 min ago." in said
    assert f"Connected now: {DEFAULT_DEVICE}." in said
    assert "From the Mac" not in said
    assert result.structured_content == {
        "code": "device_unavailable",
        "device_name": OTHER_DEVICE,
        "last_seen_ms": round(seen * 1000),
        "connected": [DEFAULT_DEVICE],
    }


async def test_an_invented_mac_is_unknown(tmp_path, monkeypatch):
    hub = FakeHub(devices=both_connected())
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[DEFAULT_DEVICE])
        result = await server.call_tool("orbit_windows", {"device": "Mac inventado"})

    assert result.is_error
    assert text_of(result).startswith("unknown_device")
    assert hub.device_requests == []


async def test_refusals_from_the_mac_name_it_too(tmp_path, monkeypatch):
    hub = FakeHub(devices=both_connected(), device_replies=[hub_rejected(504, "no_answer")])
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[DEFAULT_DEVICE])
        result = await server.call_tool("orbit_look", {})

    assert result.is_error
    assert result.content[-1].text == f"From the Mac «{DEFAULT_DEVICE}»."


async def test_a_hub_read_does_not_claim_a_mac(tmp_path, monkeypatch):
    hub = FakeHub(devices=both_connected())
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[DEFAULT_DEVICE])
        result = await server.call_tool("orbit_devices", {})

    assert "From the Mac" not in text_of(result)


async def test_the_device_argument_says_what_its_absence_means(tmp_path, monkeypatch):
    hub = FakeHub(devices=both_connected())
    async with tcp_server(hub.app) as url:
        hub.url = url
        server = await turn_server(tmp_path, monkeypatch, hub, DEVICES[DEFAULT_DEVICE])
        tools = {tool.name: tool for tool in await server.list_tools()}

    described = tools["orbit_screenshot"].input_schema["properties"]["device"]["description"]
    assert "the Mac the person is writing from" in described


async def test_an_action_result_is_read_on_the_mac_that_ran_it(bridged, tmp_path, monkeypatch):
    app, store, _adapter, owner = bridged
    writer = device(store, "Mac de prueba B")
    operation = "7d1e0000-0000-4000-8000-000000000071"
    store.operations.reserve(
        owner["device_id"],
        operation,
        json.loads(bridge_body("perform_action", owner["device_id"], action={"tool": "x"})),
    )
    store.operations.finish(owner["device_id"], operation, {"outcome": "performed"})
    key = tmp_path / "bridge.key"
    key.write_bytes(BRIDGE_KEY)
    key.chmod(0o600)
    path = write_mcp_config(
        tmp_path,
        "https://localhost",
        bridge_key_file=key,
        default_device="Mac de prueba B",
        devices={},
    )
    path.write_text(path.read_text().replace("mcp-bridge-key", BRIDGE_KEY_ID))
    monkeypatch.setenv("ORBIT_MCP_CONFIG", str(path))
    monkeypatch.setenv("ORBIT_MCP_DEVICE", writer["device_id"])
    config = Config.from_env()
    hub = HubClient(
        config,
        clock=lambda: BRIDGE_NOW_MS,
        client_factory=lambda **kwargs: httpx.AsyncClient(
            transport=httpx.ASGITransport(app), **kwargs
        ),
    )
    async with app.router.lifespan_context(app):
        result = await build_server(config, hub).call_tool(
            "orbit_action_result", {"operation_id": operation}
        )

    assert not result.is_error, text_of(result)
    assert json.loads(result.content[0].text)["outcome"] == "performed"
    assert result.content[-1].text == "From the Mac «fixture»."


# Agents-v1: an external agent (or Hermes by plugin) calls the hub's tool route
# for a claimed turn of the Mac that wrote.


def socket(http, paired):
    return http.websocket_connect("wss://localhost/v1/ws", headers=headers(paired["token"]))


def reached(mac, pending):
    """The request the named Mac receives. A call refused before reaching it
    answers at once: it fails here instead of leaving the Mac waiting. In
    green the call waits for the Mac's reply, so the wait only costs time."""
    try:
        refused = pending.result(timeout=2)
    except FutureTimeout:
        return receive(mac, "device.request")
    raise AssertionError(refused.text)


def reply(mac, frame, result):
    mac.send_json(
        {
            "v": 1,
            "id": str(uuid4()),
            "method": "device.reply",
            "params": {"request_id": frame["request_id"], "result": result},
        }
    )


def test_an_external_agent_uses_a_mac_it_names_and_reads_its_action(environment, tool_agent):
    store = environment[1]
    writer, spare = device(store, "Mac de prueba A"), device(store, "Mac de prueba B")
    with (
        client(environment) as http,
        socket(http, writer) as mac,
        socket(http, spare) as other,
        ThreadPoolExecutor() as requests,
    ):
        target, grant = claimed(http, mac, tool_agent)
        named = {"device": "Mac de prueba B"}
        pending = requests.submit(
            tool_call, http, tool_agent, "orbit_windows", target, grant, named
        )
        reply(other, reached(other, pending), {"windows": []})
        windows = pending.result(timeout=5)
        assert windows.status_code == 200, windows.text
        assert windows.json()["content"][-1]["text"] == "From the Mac «Mac de prueba B»."

        action = {**named, "action": {"tool": "fixture_action", "arguments": {}}}
        pending = requests.submit(
            tool_call,
            http,
            tool_agent,
            "orbit_perform_action",
            target,
            grant,
            action,
            key=str(uuid4()),
        )
        frame = reached(other, pending)
        receipt = {
            "state": "performed",
            "operation_id": frame["request_id"],
            "tool": "fixture_action",
            "attempted": True,
            "driver_receipt": {"ok": True},
            "retry": "no_repetir",
        }
        reply(other, frame, {"receipt": receipt})
        assert pending.result(timeout=5).status_code == 200
        args = {"operation_id": frame["request_id"]}
        result = tool_call(http, tool_agent, "orbit_action_result", target, grant, args)
        assert result.status_code == 200, result.text
        assert json.loads(result.json()["content"][0]["text"])["outcome"] == "performed"
        assert result.json()["content"][-1]["text"] == "From the Mac «Mac de prueba B»."


def test_an_external_agent_hears_which_macs_are_connected(environment, tool_agent):
    store = environment[1]
    writer = device(store, "Mac de prueba A")
    device(store, "Mac de prueba C")
    with client(environment) as http, socket(http, writer) as mac:
        target, grant = claimed(http, mac, tool_agent)
        offline = tool_call(
            http, tool_agent, "orbit_windows", target, grant, {"device": "Mac de prueba C"}
        )
        unknown = tool_call(
            http, tool_agent, "orbit_windows", target, grant, {"device": "Mac inventado"}
        )
    assert offline.status_code == 200, offline.text
    refusal = offline.json()["structuredContent"]
    assert refusal["code"] == "device_unavailable"
    assert refusal["device_name"] == "Mac de prueba C"
    assert refusal["connected"] == ["Mac de prueba A"]
    assert isinstance(refusal["last_seen_ms"], int)
    assert unknown.json()["structuredContent"]["code"] == "unknown_device"


# The hub's own agents: one orbit-mcp per Mac's connection, told that Mac.


def test_an_api_agents_orbit_mcp_serves_the_mac_of_its_connection(environment, tmp_path):
    from conftest import configured
    from test_openai_assistant import entry

    from orbit_hub.assistant.openai import build_backend

    mcp_toml = tmp_path / "mcp.toml"
    mcp_toml.write_text("# orbit-mcp validates its own file\n")
    agent = configured(entry("https://ia.example", mcp_toml))
    backend = build_backend(environment[0], agent)
    connection = backend.connection(DEVICES[OTHER_DEVICE], OTHER_DEVICE, None)
    assert connection._tools.parameters().env["ORBIT_MCP_DEVICE"] == DEVICES[OTHER_DEVICE]


def test_a_vendor_agents_orbit_mcp_serves_the_mac_of_its_connection():
    from pathlib import Path
    from types import SimpleNamespace

    from orbit_hub.assistant.agent_config import NO_INSTRUCTIONS
    from orbit_hub.assistant.claude_sdk import ClaudeProcess
    from orbit_hub.assistant.official_tools import OfficialBackend

    backend = SimpleNamespace(
        settings=SimpleNamespace(command=["/invented/claude"]),
        workspaces=SimpleNamespace(current=lambda: Path("/invented/workspace")),
        environment=dict,
        instructions=lambda: NO_INSTRUCTIONS,
        selected_model=lambda: None,
        mcp_server=lambda: {"env": {"ORBIT_MCP_AGENT": "cedar"}},
    )
    connection = OfficialBackend.connection(backend, DEVICES[DEFAULT_DEVICE], DEFAULT_DEVICE, None)
    process = ClaudeProcess(backend, connection, None)
    env = process.options().mcp_servers["orbit"]["env"]
    assert env == {"ORBIT_MCP_AGENT": "cedar", "ORBIT_MCP_DEVICE": DEVICES[DEFAULT_DEVICE]}
