"""Two paired Macs in front of one Hermes whose sessions several clients share.

`SharedHermes` is Hermes's gateway WebSocket as the hub's connections of
several Macs meet it, as the report of 25-12-2026 describes the installed
Hermes (its source is not read here):

- a stored session resumed on a second connection is the live session already
  open on the first, now attached to both;
- a request of Hermes (`approval`, `clarify`) goes to every attached client
  that declared it answers requests (`client.capabilities`);
- the first answer closes it for every client, and an error withdraws it
  (`resolve_response`); the other clients are told with `request.cancel`
  (`resolved`).

Every frame of a request is built from `contracts/hermes-server-requests.json`
(`request_frame`). `TwoMacs` runs the hub's real runtimes and Hermes
connections for «Mac de prueba A» and «Mac de prueba B». Everything here is
invented.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass, replace
from uuid import uuid4

from conftest import device, only
from support_hermes_requests import cancel_event, is_response, request_frame
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from orbit_hub.assistant.hermes import HermesBackend
from orbit_hub.protocol import ApprovalParams, ClarifyParams, SendParams
from orbit_hub.runtime import Runtimes, TurnInputTracker

MAC_A = "Mac de prueba A"
MAC_B = "Mac de prueba B"
# Waits for something the hub does next; never a measurement.
WAIT_SECONDS = 10


@dataclass
class Asked:
    """One request of Hermes: the clients it went to, every answer each sent
    (`(client, frame)`, a JSON-RPC response or a `request.answer`), and the
    one that closed it."""

    frame: dict
    sent_to: list[int]
    answers: list[tuple[int, dict]]
    closed_by: tuple[int, dict] | None = None
    qids: list[str] | None = None


class SharedHermes:
    def __init__(self):
        self.clients: list = []
        self.answering: set[int] = set()
        # Stored session -> its live session, and live session -> its clients.
        self.live_of: dict[str, str] = {}
        self.attached: dict[str, list[int]] = {}
        self.sessions = 0
        # Set: a `session.resume` is refused, as a Hermes that cannot reopen it.
        self.refuse_resume = False
        # Every request the hub sent, as (client, frame).
        self.calls: list[tuple[int, dict]] = []
        self.asked: dict[str, Asked] = {}
        self._changed = asyncio.Condition()

    # The gateway ---------------------------------------------------------

    async def serve(self, ws):
        client = len(self.clients)
        self.clients.append(ws)
        ready = {"type": "gateway.ready", "payload": {"replay_epoch": f"shared-epoch-{client}"}}
        await ws.send(json.dumps({"jsonrpc": "2.0", "method": "event", "params": ready}))
        try:
            async for raw in ws:
                frame = json.loads(raw)
                if is_response(frame):
                    await self._answered(client, frame.get("id"), frame)
                    continue
                async with self._changed:
                    self.calls.append((client, frame))
                    self._changed.notify_all()
                reply = await self._reply(client, frame)
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": frame.get("id"), **reply}))
        except ConnectionClosed:
            pass
        finally:
            for clients in self.attached.values():
                if client in clients:
                    clients.remove(client)

    async def _reply(self, client: int, frame: dict) -> dict:
        method, params = frame.get("method"), frame.get("params") or {}
        if method == "client.capabilities":
            self.answering.add(client)
            return {"result": {"server_requests": ["approval", "clarify"]}}
        if method == "session.create":
            self.sessions += 1
            live, stored = f"live-{self.sessions}", f"stored-{self.sessions}"
            self.live_of[stored] = live
            self.attached[live] = [client]
            return {"result": {"session_id": live, "stored_session_id": stored}}
        if method == "session.resume" and self.refuse_resume:
            return {"error": {"code": 5000, "message": "synthetic refusal to resume"}}
        if method == "session.resume":
            stored = params["session_id"]
            live = self.live_of.get(stored)
            if live is None:
                self.sessions += 1
                live = self.live_of[stored] = f"live-{self.sessions}"
                self.attached[live] = []
            if client not in self.attached[live]:
                self.attached[live].append(client)
            result = {"session_id": live, "resumed": stored, "hydrating": False}
            return {"result": result}
        if method == "prompt.submit":
            return {"result": {"status": "streaming"}}
        if method == "session.status":
            return {"result": {"output": "Agent Running: Yes"}}
        if method == "request.answer":
            closed = await self._answered(client, params.get("id"), frame)
            return {"result": {"status": "ok" if closed else "expired"}}
        if method == "clarify.lock":
            return {"result": await self._lock(client, params, frame)}
        return {"error": {"code": -32601, "message": f"unknown method: {method}"}}

    async def _lock(self, client: int, params: dict, frame: dict) -> dict:
        asked = self.asked.get(params.get("request_id"))
        if asked is None or asked.closed_by is not None or asked.qids is None:
            return {"status": "expired"}
        asked.qids = [qid for qid in asked.qids if qid != params.get("question_id")]
        remaining = list(asked.qids)
        if not remaining:
            await self._answered(client, params["request_id"], frame)
        return {"status": "ok", "remaining": remaining}

    async def _answered(self, client: int, request_id, frame: dict) -> bool:
        """An answer of `client`: the first closes the request for everyone."""
        asked = self.asked.get(request_id)
        if asked is None:
            return False
        async with self._changed:
            asked.answers.append((client, frame))
            first = asked.closed_by is None
            if first:
                asked.closed_by = (client, frame)
            self._changed.notify_all()
        if first:
            for other in asked.sent_to:
                if other != client:
                    await self._send(other, cancel_event(asked.frame, "resolved"))
        return first

    async def _send(self, client: int, frame: dict) -> None:
        try:
            await self.clients[client].send(json.dumps(frame))
        except ConnectionClosed:
            pass

    # What a test makes Hermes do -----------------------------------------

    async def ask(self, method: str, live: str, *, backwards=False, **values) -> dict:
        """Hermes asks every client attached to `live` that answers requests,
        in the order they attached (`backwards`: the last first)."""
        frame = request_frame(method, live, **values)
        targets = [client for client in self.attached[live] if client in self.answering]
        if backwards:
            targets.reverse()
        questions = values.get("questions")
        qids = [item["qid"] for item in questions] if questions else None
        self.asked[frame["id"]] = Asked(frame, targets, [], None, qids)
        for client in targets:
            await self._send(client, frame)
        return frame

    async def event(self, live: str, kind: str, payload: dict) -> None:
        params = {"type": kind, "session_id": live, "payload": payload}
        for client in self.attached.get(live, []):
            await self._send(client, {"jsonrpc": "2.0", "method": "event", "params": params})

    async def drop(self, client: int) -> None:
        """Hermes's side of one client's socket goes away."""
        await self.clients[client].close()

    async def closed(self, request_id: str, timeout=WAIT_SECONDS) -> tuple[int, dict]:
        """The answer that closed the request, once one has."""
        try:
            async with asyncio.timeout(timeout):
                async with self._changed:
                    while self.asked[request_id].closed_by is None:
                        await self._changed.wait()
                    return self.asked[request_id].closed_by
        except TimeoutError as error:
            raise AssertionError(f"nobody answered {request_id} within {timeout} s") from error


class TwoMacs:
    """The hub's runtimes for two paired Macs, each with its own real Hermes
    connection, and the frames each Mac receives."""

    def __init__(self, environment, tmp_path, hermes: SharedHermes):
        self.settings, self.store, _ = environment
        self.tmp_path, self.hermes = tmp_path, hermes
        self.first = device(self.store, MAC_A)["device_id"]
        self.second = device(self.store, MAC_B)["device_id"]
        self.turns: dict[tuple[str, str], str] = {}
        self._stack = AsyncExitStack()

    async def start(self) -> TwoMacs:
        server = await self._stack.enter_async_context(serve(self.hermes.serve, "127.0.0.1", 0))
        port = server.sockets[0].getsockname()[1]
        credential = self.tmp_path / f"synthetic-credential-{uuid4().hex[:8]}"
        descriptor = os.open(credential, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(descriptor, b"synthetic-token-only")
        finally:
            os.close(descriptor)
        settings = replace(
            self.settings,
            hermes_url=f"http://127.0.0.1:{port}",
            allow_insecure_localhost=True,
            hermes_credential_file=credential,
        )
        backend = HermesBackend(settings, settings.profile)
        now = lambda: 1001
        self.runtimes = Runtimes(self.store, only(backend), now, None, TurnInputTracker(now))
        self.a, self.b = self.runtimes.of(self.first), self.runtimes.of(self.second)
        self.queues = {runtime.device: runtime.subscribe() for runtime in (self.a, self.b)}
        return self

    async def close(self) -> None:
        await self.runtimes.close()
        await self._stack.aclose()

    async def send(self, runtime, text: str, session_id: str | None = None) -> str:
        turn = str(uuid4())
        _, data = await runtime.handle(
            "chat.send", SendParams(text=text, session_id=session_id), turn
        )
        self.turns[runtime.device, data["session_id"]] = turn
        return data["session_id"]

    def live(self, session_id: str) -> str:
        return self.store.chat.session(None, session_id)["runtime_id"]

    async def finish(self, runtime, session_id: str) -> None:
        """Hermes ends the conversation's turn, and its Mac reads it."""
        await self.hermes.event(
            self.live(session_id), "message.complete", {"text": "Hecho", "status": "success"}
        )
        await self.frame(runtime, "chat.completed", lambda data: data["session_id"] == session_id)

    async def settled(self, runtime) -> None:
        """Everything Hermes sent `runtime`'s connection so far has been read:
        one call there and back, read after it on the same socket."""
        await runtime.connections["default"].rpc("session.status", {"session_id": "barrier"})

    async def approve(self, runtime, session_id: str, request_id: str, choice: str):
        params = ApprovalParams(
            session_id=session_id,
            request_id=request_id,
            approved=choice != "deny",
            turn_id=self.turns[runtime.device, session_id],
            choice=choice,
        )
        return await runtime.handle("approval.respond", params, str(uuid4()))

    async def clarify(self, runtime, session_id: str, request_id: str, answer: str):
        params = ClarifyParams(session_id=session_id, request_id=request_id, answer=answer)
        return await runtime.handle("clarify.respond", params, str(uuid4()))

    def got(self, runtime, event: str) -> list[dict]:
        """The `event` frames the Mac has received so far, without waiting."""
        queue = self.queues[runtime.device]
        frames = []
        while not queue.empty():
            frame = queue.get_nowait()
            if frame is not None:
                frames.append(frame)
        # Put them back: a later `frame` wait still finds them.
        for frame in frames:
            queue.put_nowait(frame)
        return [frame["data"] for frame in frames if frame["event"] == event]

    async def frame(self, runtime, event: str, where=lambda data: True) -> dict:
        queue = self.queues[runtime.device]
        seen = []
        try:
            async with asyncio.timeout(WAIT_SECONDS):
                while True:
                    frame = await queue.get()
                    if frame is None:
                        raise AssertionError("the hub closed the Mac's stream")
                    seen.append(frame["event"])
                    if frame["event"] == event and where(frame["data"]):
                        return frame["data"]
        except TimeoutError as error:
            raise AssertionError(f"the Mac never got {event}; it got {seen}") from error
