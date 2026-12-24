"""Changes in the assistant's folders, through the hub's signed route and
orbit-mcp: journaled like an action (reserved before the Mac hears of it,
never sent twice, `unknown` when its answer is lost or late), bounded by a
body of their own, and said to the assistant with their causes and numbers.

Invented folders; the Mac is the fake of `conftest` (hub) or the loopback
fake of `support_orbit_mcp` (orbit-mcp), answering what the daemon answers.
"""

import asyncio
import json

import httpx
import pytest
from conftest import answer_bridge_once as answer_once
from conftest import bridge_body as body
from conftest import bridge_signed as signed
from conftest import connect_bridge as connect
from fastapi.responses import Response
from support_orbit_mcp import FakeHub, serving, text_of

from orbit_hub.assistant.access import CAPABILITY_GROUP, TOOLS
from orbit_hub.bridge_outcomes import (
    FILE_CHANGES,
    RESULT_PROTOCOL,
    change_outcome,
    receipt_lost,
    reply_timeout,
)
from orbit_hub.bridge_route import (
    FILE_CHANGE_ENVELOPE_BYTES,
    FILE_CHANGE_REQUEST_BYTES,
    PATH,
    BridgeReply,
    device_response,
)
from orbit_hub.device_groups import DEVICE_GROUP
from orbit_hub.private_auth import canonical
from orbit_mcp.bridge import MAX_FILE_WRITE_BYTES, MAX_PATH_BYTES

pytestmark = pytest.mark.anyio

NUBARIA = "/Users/ana/Proyectos/Nubaria"
ARCHIVO = "/Users/ana/Archivo"
ACTA = f"{NUBARIA}/acta.md"
OPERATION = "00000000-0000-4000-8000-000000000777"


def journaled(outcome: dict) -> Response:
    """What the hub answers for a change once its journal holds `outcome`."""
    reply = BridgeReply(
        200,
        {"protocol": RESULT_PROTOCOL, "state": "answered", "operation_id": OPERATION, **outcome},
    )
    return device_response(reply)


def refused_change(refusal: dict, version="0.19.0") -> Response:
    return journaled(
        {**change_outcome({"refusal": refusal}), "device_version": version},
    )


async def call(tmp_path, reply, tool, arguments):
    hub = FakeHub(device_replies=[reply] if reply is not None else [])
    async with serving(tmp_path, hub) as (_client, server):
        result = await server.call_tool(tool, arguments)
    return hub, result


# The tools and their schemas


async def test_the_four_change_tools_exist_with_strict_parameters(tmp_path):
    async with serving(tmp_path, FakeHub()) as (_client, server):
        tools = {tool.name: tool for tool in await server.list_tools()}
    for name, parameters in {
        "orbit_files_write": {"path", "text", "mode", "device"},
        "orbit_files_make_folder": {"path", "device"},
        "orbit_files_move": {"from_path", "to_path", "device"},
        "orbit_files_trash": {"path", "device"},
    }.items():
        schema = tools[name].input_schema
        assert set(schema["properties"]) == parameters, name
        description = tools[name].description
        assert "Read and change" in description and "repeat" in description, name
    assert tools["orbit_files_write"].input_schema["properties"]["mode"]["enum"] == [
        "create",
        "replace",
        "append",
    ]
    assert str(MAX_FILE_WRITE_BYTES) in tools["orbit_files_write"].description
    assert "Trash" in tools["orbit_files_trash"].description
    assert "never overwrites" in tools["orbit_files_move"].description
    for name in ("orbit_files_list", "orbit_files_search", "orbit_files_read"):
        assert "Read-only" not in tools[name].description, name


def test_every_change_is_of_the_files_group_and_the_folders_device_group():
    assert FILE_CHANGES == {"files_write", "files_make_folder", "files_move", "files_trash"}
    for capability in FILE_CHANGES:
        assert CAPABILITY_GROUP[capability] == "files"
        assert DEVICE_GROUP[capability] == "folders"
    assert {
        "orbit_files_write",
        "orbit_files_make_folder",
        "orbit_files_move",
        "orbit_files_trash",
    } <= set(TOOLS["files"])


async def test_text_of_48000_bytes_is_sent_and_48001_is_refused_with_both_numbers(tmp_path):
    done = journaled(
        change_outcome(
            {
                "result": {
                    "change": "written",
                    "path": ACTA,
                    "mode": "create",
                    "bytes_written": 48_000,
                    "size_bytes": 48_000,
                }
            }
        )
    )
    hub, result = await call(
        tmp_path, done, "orbit_files_write", {"path": ACTA, "text": "a" * 48_000, "mode": "create"}
    )
    assert not result.is_error, text_of(result)
    assert text_of(result).startswith(
        f"Created {ACTA}: 48000 bytes written; the file has 48000 bytes."
    ), text_of(result)
    assert hub.device_requests[0]["capability"] == "files_write"
    hub, result = await call(
        tmp_path, None, "orbit_files_write", {"path": ACTA, "text": "a" * 48_001, "mode": "append"}
    )
    assert result.is_error
    assert "48001" in text_of(result) and "48000" in text_of(result), text_of(result)
    assert hub.device_requests == []
    hub, result = await call(
        tmp_path, None, "orbit_files_write", {"path": ACTA, "text": "a\x01b", "mode": "append"}
    )
    assert result.is_error and "control characters" in text_of(result), text_of(result)
    assert hub.device_requests == []


async def test_each_change_says_what_it_did_with_its_paths(tmp_path):
    cases = [
        (
            "orbit_files_make_folder",
            {"path": f"{NUBARIA}/2026"},
            {"change": "folder_made", "path": f"{NUBARIA}/2026"},
            f"Created the folder {NUBARIA}/2026/.",
        ),
        (
            "orbit_files_move",
            {"from_path": ACTA, "to_path": f"{NUBARIA}/2026/acta.md"},
            {"change": "moved", "from": ACTA, "to": f"{NUBARIA}/2026/acta.md"},
            f"Moved {ACTA} to {NUBARIA}/2026/acta.md.",
        ),
        (
            "orbit_files_trash",
            {"path": ACTA},
            {"change": "trashed", "path": ACTA, "trashed_to": "/Users/ana/.Trash/acta.md"},
            "/Users/ana/.Trash/acta.md and can be put back",
        ),
    ]
    for tool, arguments, result, said in cases:
        hub, answer = await call(
            tmp_path, journaled(change_outcome({"result": result})), tool, arguments
        )
        assert not answer.is_error, text_of(answer)
        assert said in text_of(answer), text_of(answer)
    # The move travels as the capability's `from` and `to`.
    hub, _ = await call(
        tmp_path,
        journaled(change_outcome({"result": cases[1][2]})),
        "orbit_files_move",
        cases[1][1],
    )
    assert hub.device_requests[0]["parameters"] == {"from": ACTA, "to": f"{NUBARIA}/2026/acta.md"}


# What the assistant is told when a change does not happen


async def test_a_read_only_folder_names_the_folder_and_its_level(tmp_path):
    _hub, result = await call(
        tmp_path,
        refused_change(
            {
                "code": "folder_read_only",
                "path": f"{ARCHIVO}/x.md",
                "folder": ARCHIVO,
                "level": "read",
                "retry": {"kind": "after_fix"},
            }
        ),
        "orbit_files_write",
        {"path": f"{ARCHIVO}/x.md", "text": "x", "mode": "create"},
    )
    said = text_of(result)
    assert result.is_error and said.startswith("folder_read_only: "), said
    assert f"{ARCHIVO}/x.md" in said and ARCHIVO in said and "«Read only»" in said, said
    assert "Settings" in said and "outside" not in said, said


async def test_the_root_and_a_cause_of_the_disk_are_said_with_their_facts(tmp_path):
    _hub, result = await call(
        tmp_path,
        refused_change({"code": "folder_root", "path": NUBARIA, "retry": {"kind": "after_fix"}}),
        "orbit_files_trash",
        {"path": NUBARIA},
    )
    assert "never moved, renamed or sent to the Trash" in text_of(result), text_of(result)
    _hub, result = await call(
        tmp_path,
        refused_change(
            {
                "code": "file_unavailable",
                "path": ACTA,
                "cause": {"kind": "permission_denied", "errno": 13},
                "retry": {"kind": "after_fix"},
            }
        ),
        "orbit_files_write",
        {"path": ACTA, "text": "x", "mode": "replace"},
    )
    assert "errno 13" in text_of(result) and "nothing changed" in text_of(result)


@pytest.mark.parametrize(
    "outcome,cause",
    [
        (
            change_outcome(
                {
                    "refusal": {
                        "code": "file_change_unknown",
                        "path": ACTA,
                        "cause": {"kind": "timeout", "waited_ms": 20_001, "deadline_ms": 20_000},
                        "retry": {"kind": "check_outcome"},
                    }
                }
            ),
            "within 20000 ms",
        ),
        (reply_timeout(30_000, "files_write"), "did not answer in time"),
        (receipt_lost("files_write"), "lost on its way"),
    ],
)
async def test_a_change_whose_answer_was_lost_is_unknown_never_request_it_again(
    tmp_path, outcome, cause
):
    _hub, result = await call(
        tmp_path,
        journaled(outcome),
        "orbit_files_write",
        {"path": ACTA, "text": "x", "mode": "append"},
    )
    said = text_of(result)
    assert result.is_error and said.startswith("file_change_unknown: "), said
    assert "It is not known whether the change" in said and cause in said, said
    assert "orbit_files_list or orbit_files_read before repeating it" in said, said
    assert "Request it again" not in said, said


async def test_a_mac_too_old_to_change_files_is_told_to_update(tmp_path):
    # What Orbit 0.18.4 answers today to a capability it does not know
    # (`device_bridge::admits`), measured on that code: an invalid request.
    old = refused_change(
        {
            "code": "invalid_parameter",
            "parameter": "request",
            "expected": {"kind": "valid_identifier"},
            "retry": {"kind": "after_fix"},
        },
        version="0.18.4",
    )
    _hub, result = await call(tmp_path, old, "orbit_files_make_folder", {"path": f"{NUBARIA}/2026"})
    said = text_of(result)
    assert said.startswith("files_change_unsupported: "), said
    assert "0.18.4" in said and "older" in said and "updated" in said, said


# The hub's route: the journal and the body


async def test_a_file_change_body_fits_at_its_worst():
    device_id = "\x01" * 128
    empty = canonical(
        {
            "protocol": "orbit_device_bridge_v1",
            "device_id": device_id,
            "capability": "files_write",
            "parameters": {"path": "", "text": "", "mode": "replace"},
            "agent_id": "a" * 32,
        }
    )
    assert len(empty) == FILE_CHANGE_ENVELOPE_BYTES
    worst = canonical(
        {
            "protocol": "orbit_device_bridge_v1",
            "device_id": device_id,
            "capability": "files_write",
            "parameters": {
                "path": "/" + "\x01" * (MAX_PATH_BYTES - 1),
                "text": '"' * MAX_FILE_WRITE_BYTES,
                "mode": "replace",
            },
            "agent_id": "a" * 32,
        }
    )
    # Two bytes for each text byte, six for each path byte but the slash.
    assert len(worst) == FILE_CHANGE_ENVELOPE_BYTES + 2 * MAX_FILE_WRITE_BYTES + 1 + 6 * 1023
    assert len(worst) <= FILE_CHANGE_REQUEST_BYTES < 128 * 1024


async def test_a_change_body_over_its_ceiling_is_refused_with_both_numbers(bridged):
    app, _store, _adapter, owner = bridged
    fits = body("files_write", owner["device_id"], path=ACTA, text="", mode="append")
    request = json.loads(fits)
    request["parameters"]["text"] = "x" * (FILE_CHANGE_REQUEST_BYTES - len(fits))
    fits = json.dumps(request, separators=(",", ":")).encode()
    assert len(fits) == FILE_CHANGE_REQUEST_BYTES
    over = fits[:-3] + b'x"}}'
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://localhost"
        ) as client,
    ):
        admitted = await client.post(PATH, content=fits, headers=signed(fits))
        refused = await client.post(PATH, content=over, headers=signed(over))
        read = body("files_read", owner["device_id"], path="/" + "x" * 8200)
        refused_read = await client.post(PATH, content=read, headers=signed(read))
    # Past the body check, the Mac is not connected.
    assert admitted.status_code == 404, admitted.json()
    assert refused.status_code == 400
    assert refused.json()["refusal"]["bytes"] == FILE_CHANGE_REQUEST_BYTES + 1
    assert refused.json()["refusal"]["max_bytes"] == FILE_CHANGE_REQUEST_BYTES
    # A read keeps its own, smaller bound.
    assert refused_read.json()["refusal"]["max_bytes"] == 8192


async def post_change(app, owner, mac_answer, **parameters):
    service = app.state.device_bridge
    payload = body("files_write", owner["device_id"], **parameters)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="https://localhost"
    ) as client:
        mac = asyncio.create_task(mac_answer(service))
        response = await client.post(PATH, content=payload, headers=signed(payload))
        entry = await mac
    return response, entry


async def test_a_change_is_journaled_before_the_mac_and_answered_from_the_journal(bridged):
    app, store, adapter, owner = bridged
    done = {
        "change": "written",
        "path": ACTA,
        "mode": "create",
        "bytes_written": 1,
        "size_bytes": 1,
    }
    async with app.router.lifespan_context(app):
        await connect(app, store, adapter, owner)

        async def mac(service):
            entry = await answer_once(service, {"result": done})
            return entry

        response, entry = await post_change(app, owner, mac, path=ACTA, text="x", mode="create")
    assert response.status_code == 200, response.json()
    assert response.json()["outcome"] == "performed"
    assert response.json()["result"] == done
    stored = store.operations.get(owner["device_id"], entry.request_id)
    assert stored["status"] == "completed" and stored["response"]["outcome"] == "performed"


async def test_a_change_the_mac_never_confirms_is_unknown_and_never_sent_again(
    bridged, monkeypatch
):
    import orbit_hub.bridge_route as module

    monkeypatch.setattr(module, "ACTION_REPLY_TIMEOUT_SECONDS", 0.05)
    app, store, adapter, owner = bridged
    async with app.router.lifespan_context(app):
        await connect(app, store, adapter, owner)
        service = app.state.device_bridge
        sent = []
        publish = service.runtimes[owner["device_id"]].publish

        async def counted(frame):
            sent.append(frame)
            await publish(frame)

        service.runtimes[owner["device_id"]].publish = counted

        async def silent(service):
            for _ in range(200):
                if service.bridge.pending:
                    return next(iter(service.bridge.pending.values()))
                await asyncio.sleep(0.01)
            raise AssertionError("the change never reached the Mac")

        response, entry = await post_change(app, owner, silent, path=ACTA, text="x", mode="append")
        # A late answer reaches nobody and changes nothing in the journal.
        assert service.bridge.resolve(entry.request_id, owner["device_id"]) is None
    assert response.status_code == 200
    assert response.json()["outcome"] == "unknown"
    assert response.json()["code"] == "device_reply_timeout"
    assert "orbit_files_list" in response.json()["next_step"]
    assert len(sent) == 1
    stored = store.operations.get(owner["device_id"], entry.request_id)
    assert stored["response"]["outcome"] == "unknown"


async def test_a_change_whose_receipt_is_lost_stays_unknown(bridged):
    app, store, adapter, owner = bridged
    async with app.router.lifespan_context(app):
        await connect(app, store, adapter, owner)
        service = app.state.device_bridge

        async def lose_receipt(waiter, timeout):
            raise RuntimeError("synthetic loss")

        service.wait_for_reply = lose_receipt

        async def nobody(service):
            return None

        response, _ = await post_change(app, owner, nobody, path=ACTA, text="x", mode="append")
    assert response.json()["outcome"] == "unknown"
    assert response.json()["code"] == "receipt_lost"
    assert "before repeating it" in response.json()["next_step"]


async def test_the_folders_listing_says_each_level_before_any_change(tmp_path):
    from support_orbit_mcp import answered

    listing = answered(
        {
            "entries": [
                {"name": NUBARIA, "kind": "folder", "level": "change"},
                {"name": ARCHIVO, "kind": "folder", "level": "read"},
            ],
            "total": 2,
            "after_index": 0,
        }
    )
    _hub, result = await call(tmp_path, listing, "orbit_files_list", {})
    said = text_of(result)
    assert f"- {NUBARIA}/ (Read and change)" in said, said
    assert f"- {ARCHIVO}/ (Read only)" in said, said


def test_every_change_tool_has_one_label_while_it_runs():
    from orbit_hub.assistant.activity import mac_step, tool_copy, tool_label

    for tool in (
        "orbit_files_write",
        "orbit_files_make_folder",
        "orbit_files_move",
        "orbit_files_trash",
    ):
        assert tool_copy(f"mcp__orbit__{tool}", {}) == ({"code": "orbit_files_change"}, "folders")
        assert tool_label(tool, {}) == ("Changing files", "the folders")
        assert mac_step(tool, {}) == (True, None)
