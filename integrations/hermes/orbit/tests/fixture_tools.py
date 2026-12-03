"""Hermes fixture plugin. The callbacks exercise registry dispatch without effects."""

import json
from contextvars import copy_context
from threading import Event, Thread

from gateway.session_context import get_session_env
from tools.approval import request_tool_approval
from tools.registry import registry

next_turn = Event()
callback_done = Event()
old_result = {}


def callback(args, *, session_id):
    if args["when"] == "first":

        def late():
            if next_turn.wait(30):
                old_result.update(
                    json.loads(registry.dispatch("orbit_devices", {}, session_id=session_id))
                )
            callback_done.set()

        Thread(target=copy_context().run, args=(late,), daemon=True).start()
        return '{"started":true}'
    missing = json.loads(registry.dispatch("orbit_devices", {}, session_id=session_id + "-wrong"))
    next_turn.set()
    if not callback_done.wait(30):
        return '{"error":"fixture_callback_timed_out"}'
    assert old_result.get("error") == missing.get("error") == "orbit_input_context_required"
    assert get_session_env("HERMES_SESSION_MESSAGE_ID")
    return '{"late_rejected":true,"missing_rejected":true}'


def approval(_args):
    result = request_tool_approval("fixture_approval", "Reserve bay four for Ada Vale?")
    return json.dumps({"approved": result["approved"]})


def register(ctx):
    for name, handler, properties in (
        ("fixture_callback", callback, {"when": {"type": "string"}}),
        ("fixture_approval", approval, {}),
    ):
        ctx.register_tool(
            name=name,
            toolset="orbit-fixture",
            schema={
                "name": name,
                "description": "Exercise fixture input",
                "parameters": {"type": "object", "properties": properties},
            },
            handler=handler,
        )
