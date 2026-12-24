"""The test hub's chat frames with the Mac, in the order the hub read and wrote them.

Check 28 asks when the Mac sent a queued message: no `chat.send` with its id
before the turn in progress has its `chat.completed`, and after «Enviar ya»
the `chat.interrupt` of that turn before the `chat.send`. The hub itself
cannot say it: it holds a `chat.send` until the turn under way settles
(server/orbit_hub/runtime/send.py, `_turn_settled`), so what it stores is in
the right order whenever the Mac sent it. This records the frames where the
test hub meets the Mac's WebSocket, numbered as they pass, so the order is the
hub's own sequence and never a clock.

Only names and identifiers are kept: a frame's method or event, its id, the
`client_id` of a `chat.send`, the `turn_id` of a `chat.interrupt` and the
status of a `chat.completed`. Never a text. isolated_hub.serve wraps the test
hub with `recorder`; nothing else of the hub changes.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

# What the Mac sends that check 28 orders, and what the hub answers it with.
METHODS = ("chat.send", "chat.interrupt")
EVENTS = ("chat.completed",)


def summary(direction: str, text: str | None) -> dict | None:
    """The identifiers of one text frame, or None for a frame check 28 does not order."""
    if not isinstance(text, str):
        return None
    try:
        frame = json.loads(text)
    except ValueError:
        return None
    if not isinstance(frame, dict):
        return None
    params = frame.get("params") if isinstance(frame.get("params"), dict) else {}
    data = frame.get("data") if isinstance(frame.get("data"), dict) else {}
    if direction == "in" and frame.get("method") in METHODS:
        row = {"dir": "in", "name": frame["method"], "id": frame.get("id")}
        for key in ("client_id", "turn_id"):
            if isinstance(params.get(key), str):
                row[key] = params[key]
        return row
    if direction == "out" and frame.get("event") in EVENTS:
        return {
            "dir": "out",
            "name": frame["event"],
            "id": frame.get("id"),
            "status": data.get("status"),
        }
    return None


def recorder(app, path: Path):
    """`app` with every chat frame check 28 orders appended to `path` as it
    passes, one JSON line each with its number `n`."""
    numbers = itertools.count(1)

    def note(direction: str, message: dict) -> None:
        row = summary(direction, message.get("text"))
        if row is not None:
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps({"n": next(numbers), **row}) + "\n")

    async def wrapped(scope, receive, send):
        if scope.get("type") != "websocket":
            await app(scope, receive, send)
            return

        async def receiving():
            message = await receive()
            if message.get("type") == "websocket.receive":
                note("in", message)
            return message

        async def sending(message):
            if message.get("type") == "websocket.send":
                note("out", message)
            await send(message)

        await app(scope, receiving, sending)

    return wrapped


def read(path: Path, ids: set[str]) -> list[dict]:
    """The recorded frames that name one of `ids`, in the hub's order; none
    when the hub never wrote the file."""
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [row for row in rows if ids & {row.get("id"), row.get("client_id"), row.get("turn_id")}]
