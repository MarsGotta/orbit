"""Agents-v1 tool calls through real HTTP routes and a synthetic Mac socket."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from conftest import device
from support_app import client
from test_external_agents import admin, claim, headers, publish, receive, refused, send, turn_path

from orbit_hub.assistant.access import default_groups
from orbit_hub.assistant.agent_config import AgentConfigStore
from orbit_hub.external_agents.admin import register

TOOLS = "/v1/agents/tools"


@pytest.fixture
def tool_agent(environment):
    settings, store, _ = environment
    return headers(
        register(
            store,
            settings,
            "birch",
            "Birch",
            (
                "events:read",
                "messages:write",
                "tools:screen",
                "tools:control",
                "tools:generated_ui",
            ),
        )
    )


def test_owner_can_grant_individual_tool_groups(environment, capsys):
    try:
        token = admin(
            environment,
            capsys,
            "add-external",
            "--id",
            "elm",
            "--name",
            "Elm",
            "--permission",
            "tools:screen",
        )
    except SystemExit as error:
        pytest.fail(f"Registration rejected the tools:screen scope (exit {error.code})")
    with client(environment) as http:
        auth = headers(token)
        assert http.get("/v1/agents/me", headers=auth).json()["permissions"] == ["tools:screen"]
        assert {tool["name"] for tool in http.get(TOOLS, headers=auth).json()["tools"]} == {
            "orbit_windows",
            "orbit_screenshot",
            "orbit_look",
            "orbit_selected_text",
        }


def tool_call(http, auth, name, target, grant, arguments=None, *, key=None):
    conversation, turn = target
    return http.post(
        f"{TOOLS}/{name}",
        headers={**auth, **({"Idempotency-Key": key} if key else {})},
        json={
            "conversation_id": conversation,
            "turn_id": turn,
            "grant": grant,
            "arguments": arguments or {},
        },
    )


def claimed(http, mac, auth, **extra):
    target = send(mac, **extra)
    response = claim(http, auth, turn_path(*target))
    assert response.status_code == 200, response.text
    return target, response.json()["grant"]


def test_catalogue_and_dispatch_require_scope_and_live_orbit_group(environment, tool_agent):
    store = environment[1]
    mac_auth = headers(device(store)["token"])
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        refused(http.get(TOOLS, headers=mac_auth), 401, "credential_invalid")
        catalogue = http.get(TOOLS, headers=tool_agent)
        assert catalogue.status_code == 200, catalogue.text
        by_name = {item["name"]: item for item in catalogue.json()["tools"]}
        assert "orbit_windows" in by_name
        assert {"emit_ui", "ui_components"} <= by_name.keys()
        assert "orbit_calendar" not in by_name
        assert by_name["orbit_perform_action"]["inputSchema"]["properties"]["action"]
        target, grant = claimed(http, mac, tool_agent)
        refusal = refused(
            tool_call(http, tool_agent, "orbit_calendar", target, grant),
            403,
            "permission_missing",
        )
        assert refusal["permission"] == "tools:calendar"
        AgentConfigStore(store).set_access("birch", {**default_groups(), "screen": False})
        assert "orbit_windows" not in {
            item["name"] for item in http.get(TOOLS, headers=tool_agent).json()["tools"]
        }
        refusal = refused(
            tool_call(http, tool_agent, "orbit_windows", target, grant),
            403,
            "agent_access_disabled",
        )
        assert refusal["group"] == "screen"


def test_read_tool_uses_the_turn_device_and_mcp_reply_validation(environment, tool_agent):
    store = environment[1]
    mac_auth = headers(device(store, "Ada’s Mac")["token"])
    device(store, "Birch Spare")
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
        ThreadPoolExecutor() as requests,
    ):
        target, grant = claimed(http, mac, tool_agent)
        # Another paired Mac may be named (SES-hub); this one is not connected.
        offline = tool_call(
            http, tool_agent, "orbit_windows", target, grant, {"device": "Birch Spare"}
        )
        assert offline.status_code == 200, offline.text
        assert offline.json()["structuredContent"]["code"] == "device_unavailable"
        assert offline.json()["structuredContent"]["device_name"] == "Birch Spare"
        refused(
            tool_call(http, tool_agent, "orbit_screenshot", target, grant, {"full_screen": "true"}),
            422,
            "invalid_parameters",
        )
        for windows in ([{"application": "Birch Sketch", "title": "Seed tray"}], "invalid"):
            pending = requests.submit(tool_call, http, tool_agent, "orbit_windows", target, grant)
            frame = receive(mac, "device.request")
            assert frame["capability"] == "screen_sources"
            assert frame["agent"] == {"id": "birch", "name": "Birch"}
            mac.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "method": "device.reply",
                    "params": {"request_id": frame["request_id"], "result": {"windows": windows}},
                }
            )
            response = pending.result(timeout=5)
            if isinstance(windows, list):
                assert response.status_code == 200, response.text
                assert json.loads(response.json()["content"][0]["text"]) == windows
            else:
                assert response.json()["isError"] is True
                assert response.json()["structuredContent"]["code"] == "device_reply_invalid"


def test_mac_action_reserves_before_dispatch_and_never_redispatches_after_lost_receipt(
    environment, tool_agent, monkeypatch
):
    store = environment[1]
    owner = device(store)
    finish_receipt = Event()

    async def lose_receipt(waiter, _seconds):
        from anyio import to_thread

        if not await to_thread.run_sync(finish_receipt.wait, 5):
            raise AssertionError("Synthetic Mac did not observe the action")
        waiter.cancel()
        raise TimeoutError

    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=headers(owner["token"])) as mac,
        ThreadPoolExecutor() as requests,
    ):
        assert http.get(TOOLS, headers=tool_agent).status_code == 200
        service = http.app.state.device_bridge
        monkeypatch.setattr(service, "wait_for_reply", lose_receipt)
        target, grant = claimed(http, mac, tool_agent)
        other, other_grant = claimed(http, mac, tool_agent)
        key = str(uuid4())
        arguments = {"action": {"tool": "fixture_action", "arguments": {"item": "Tray A"}}}
        pending = requests.submit(
            tool_call, http, tool_agent, "orbit_perform_action", target, grant, arguments, key=key
        )
        frame = receive(mac, "device.request")
        assert frame["capability"] == "perform_action" and frame["parameters"] == arguments
        operation_id = frame["request_id"]
        assert store.operations.get(owner["device_id"], operation_id) == {
            "status": "pending",
            "response": None,
        }
        try:
            concurrent = tool_call(
                http, tool_agent, "orbit_perform_action", target, grant, arguments, key=key
            )
            assert concurrent.status_code == 200
            current = json.loads(concurrent.json()["content"][0]["text"])
            assert (current["operation_id"], current["outcome"]) == (operation_id, "in_progress")
        finally:
            finish_receipt.set()
        response = pending.result(timeout=5)
        assert response.status_code == 200, response.text
        receipt = json.loads(response.json()["content"][0]["text"])
        assert receipt["operation_id"] == operation_id
        assert receipt["outcome"] == "unknown" and receipt["code"] == "device_reply_timeout"
        args = {"operation_id": operation_id}
        denied = tool_call(http, tool_agent, "orbit_action_result", other, other_grant, args)
        assert denied.json()["structuredContent"]["code"] == "operation_not_found"
        done = publish(
            http,
            tool_agent,
            turn_path(*target),
            grant,
            {"type": "turn.finished", "status": "completed"},
        )
        assert done.status_code == 200
        result = tool_call(http, tool_agent, "orbit_action_result", target, grant, args)
        assert json.loads(result.json()["content"][0]["text"]) == receipt
        replay = tool_call(
            http, tool_agent, "orbit_perform_action", target, grant, arguments, key=key
        )
        assert replay.json() == response.json()
        changed = {"action": {"tool": "fixture_action", "arguments": {"item": "Tray B"}}}
        refused(
            tool_call(http, tool_agent, "orbit_perform_action", target, grant, changed, key=key),
            409,
            "idempotency_collision",
        )
        assert (
            store.operations.get(owner["device_id"], operation_id)["response"]["outcome"]
            == "unknown"
        )

    with client(environment) as restarted:
        recovered = tool_call(
            restarted, tool_agent, "orbit_perform_action", target, grant, arguments, key=key
        )
        assert recovered.json() == response.json()


def test_revoking_the_installation_discards_a_read_already_sent_to_the_mac(
    environment,
    tool_agent,
    capsys,
):
    mac_auth = headers(device(environment[1])["token"])
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
        ThreadPoolExecutor() as requests,
    ):
        target, grant = claimed(http, mac, tool_agent)
        pending = requests.submit(tool_call, http, tool_agent, "orbit_windows", target, grant)
        frame = receive(mac, "device.request")
        admin(environment, capsys, "revoke", "birch")
        mac.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "method": "device.reply",
                "params": {
                    "request_id": frame["request_id"],
                    "result": {
                        "windows": [{"application": "Birch Sketch", "title": "Synthetic secret"}]
                    },
                },
            }
        )
        result = pending.result(timeout=5)
        refused(result, 401, "credential_revoked")
        assert "Synthetic secret" not in result.text


def test_tool_calls_require_assigned_claimed_turn_and_stop_fences_effects(environment, tool_agent):
    mac_auth = headers(device(environment[1])["token"])
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        target = send(mac)
        refused(
            tool_call(http, tool_agent, "orbit_windows", target, "A" * 43),
            409,
            "attempt_substituted",
        )
        grant = claim(http, tool_agent, turn_path(*target)).json()["grant"]
        refused(
            tool_call(http, tool_agent, "orbit_windows", (target[0], str(uuid4())), grant),
            404,
            "conversation_unassigned",
        )
        stop = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": stop,
                "method": "chat.interrupt",
                "params": {"session_id": target[0], "turn_id": target[1]},
            }
        )
        receive(mac, "chat.interrupted", stop)
        refused(
            tool_call(
                http,
                tool_agent,
                "orbit_perform_action",
                target,
                grant,
                {"action": {"tool": "fixture_action"}},
                key=str(uuid4()),
            ),
            409,
            "turn_cancelled",
        )


def test_emit_ui_and_final_text_share_one_durable_answer(environment, tool_agent):
    mac_auth = headers(device(environment[1])["token"])
    with (
        client(environment) as http,
        http.websocket_connect(
            "wss://localhost/v1/ws",
            headers={**mac_auth, "x-orbit-chat-ui": "1"},
        ) as mac,
    ):
        target, grant = claimed(http, mac, tool_agent)
        response = tool_call(
            http,
            tool_agent,
            "ui_components",
            target,
            grant,
            {"names": ["ki-note"]},
        )
        assert response.status_code == 200 and not response.json()["isError"], response.text
        oversized = tool_call(
            http,
            tool_agent,
            "ui_components",
            target,
            grant,
            {"names": ["ki-note"] * 5},
        ).json()
        assert oversized["isError"] and oversized["structuredContent"]["count"] == 5
        assert oversized["structuredContent"]["max_names"] == 4
        surface = {
            "version": 1,
            "root": {"component": "ki-note", "slots": {"": ["Birch Workshop"]}},
            "fallback": "Birch Workshop opens at ten.",
        }
        response = tool_call(http, tool_agent, "emit_ui", target, grant, surface)
        assert response.status_code == 200 and not response.json()["isError"], response.text
        assert receive(mac, "chat.ui", target[1])["session_id"] == target[0]
        path = turn_path(*target)
        assert (
            publish(
                http, tool_agent, path, grant, {"type": "message", "text": "Schedule."}
            ).status_code
            == 200
        )
        assert (
            publish(
                http,
                tool_agent,
                path,
                grant,
                {"type": "turn.finished", "status": "completed"},
            ).status_code
            == 200
        )
        history = http.get(f"/v1/sessions/{target[0]}/messages", headers=mac_auth).json()[
            "messages"
        ]
        assert [row["role"] for row in history] == ["user", "assistant"]
        assert history[-1]["text"] == "Schedule.\n\nBirch Workshop opens at ten."


def test_emit_ui_stays_with_its_claimed_turn_while_another_send_waits(
    environment, tool_agent, monkeypatch
):
    from orbit_hub.runtime.send import TurnSender

    store = environment[1]
    mac_auth = headers(device(store)["token"])
    waiting = Event()
    settle = TurnSender._turn_settled

    async def watch_waiting(sender, session_id):
        if sender.runtime.turn_ids.get(session_id) is not None:
            waiting.set()
        return await settle(sender, session_id)

    monkeypatch.setattr(TurnSender, "_turn_settled", watch_waiting)
    with (
        client(environment) as http,
        http.websocket_connect(
            "wss://localhost/v1/ws", headers={**mac_auth, "x-orbit-chat-ui": "1"}
        ) as mac,
    ):
        target, grant = claimed(http, mac, tool_agent, text="Birch Workshop schedule")
        session, turn = target
        queued = str(uuid4())
        mac.send_json(
            {
                "v": 1,
                "id": queued,
                "method": "chat.send",
                "params": {"session_id": session, "text": "Birch Workshop seating"},
            }
        )
        assert waiting.wait(5)
        history = http.get(f"/v1/sessions/{session}/messages", headers=mac_auth).json()["messages"]
        [origin] = history
        # The real send waits before committing. Seed a later row to exercise
        # the origin lookup independently of when waiting sends are persisted.
        store.chat.append_message(session, "user", "Birch seating draft", now_ms=1001001)

        surface = {
            "version": 1,
            "root": {"component": "ki-note", "slots": {"": ["Birch Workshop schedule"]}},
        }
        published = tool_call(http, tool_agent, "emit_ui", target, grant, surface)
        assert published.status_code == 200 and not published.json()["isError"], published.text
        notice = receive(mac, "chat.ui", turn)
        with store.read_snapshot() as db:
            surface_origin = db.execute(
                "SELECT ui_turn FROM messages WHERE session_id=? AND id=?",
                (session, notice["message_id"]),
            ).fetchone()
        assert surface_origin["ui_turn"] == origin["id"]
        assert (
            tool_call(http, tool_agent, "emit_ui", target, grant, surface).json()
            == published.json()
        )
        path = turn_path(*target)
        final = publish(http, tool_agent, path, grant, {"type": "message", "text": "Schedule."})
        assert final.status_code == 200, final.text
        assert final.json()["message_id"] == str(notice["message_id"])
        done = publish(
            http, tool_agent, path, grant, {"type": "turn.finished", "status": "completed"}
        )
        assert done.status_code == 200, done.text
        assert receive(mac, "chat.session", queued)["session_id"] == session


def test_full_catalogue_and_hub_tools_with_explicit_grants(environment):
    from orbit_hub.assistant.access import TOOLS as GROUP_TOOLS

    settings, store, _ = environment
    scopes = [f"tools:{group}" for group in (*GROUP_TOOLS, "devices", "attachments", "skills")]
    auth = headers(register(store, settings, "birch", "Birch", ("events:read", *scopes)))
    mac_auth = headers(device(store, "Ada’s Mac")["token"])
    device(store, "Birch Spare")
    with (
        client(environment) as http,
        http.websocket_connect("wss://localhost/v1/ws", headers=mac_auth) as mac,
    ):
        listing = http.get(TOOLS, headers=auth)
        assert listing.status_code == 200, listing.text
        assert {tool["name"] for tool in listing.json()["tools"]} == {
            "orbit_devices",
            "orbit_attachment",
            "orbit_skill",
            *(name for group in GROUP_TOOLS.values() for name in group),
        }
        target, grant = claimed(http, mac, auth)
        inventory = tool_call(http, auth, "orbit_devices", target, grant)
        assert inventory.status_code == 200 and not inventory.json()["isError"], inventory.text
        contents = inventory.json()["content"]
        # Every paired Mac, since a tool may name any of them (SES-hub).
        assert "Ada’s Mac" in contents[0]["text"] and "Birch Spare" in contents[0]["text"]
        meeting_list = tool_call(http, auth, "orbit_meetings", target, grant)
        assert meeting_list.status_code == 200 and not meeting_list.json()["isError"], (
            meeting_list.text
        )
        attachment = tool_call(
            http, auth, "orbit_attachment", target, grant, {"attachment_id": str(uuid4())}
        )
        assert attachment.json()["structuredContent"]["code"] == "attachment_not_found"
