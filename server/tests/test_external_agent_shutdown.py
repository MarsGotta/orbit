"""Drain a real Uvicorn hub with an external agent waiting on loopback."""

import asyncio
import signal
import socket
from argparse import Namespace
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace
from uuid import uuid4

import httpx
import uvicorn
from conftest import device
from test_external_agents import admin, headers

from orbit_hub.cli import serve
from orbit_hub.external_agents.protocol import WAIT_SECONDS

EVENTS = "/v1/agents/events"
PROMPT = "When does the Birch Workshop start?"
# Seven idle shutdowns took at most 0.195 s. One second gives the server's
# normal drain and teardown five times that budget without allowing a 25 s poll.
SHUTDOWN_SECONDS = 1.0


@asynccontextmanager
async def running_hub(settings, monkeypatch):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        settings = replace(settings, allow_insecure_localhost=True, allowed_hosts=("127.0.0.1",))
        servers = []

        def capture(server):
            server.started = True  # Let uvicorn.run return the captured server.
            servers.append(server)

        args = Namespace(host="127.0.0.1", port=port, tls_cert=None, tls_key=None)
        with monkeypatch.context() as patch:
            patch.setattr(uvicorn.Server, "run", capture)
            patch.setattr(uvicorn.Config, "configure_logging", lambda _: None)
            serve(settings, args)
        [server] = servers
        server.started = False
        server.capture_signals = nullcontext
        ready = asyncio.Event()
        startup = server.startup

        async def watch_startup(sockets):
            await startup(sockets=sockets)
            if server.started:
                ready.set()

        server.startup = watch_startup
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(WAIT_SECONDS):
                await ready.wait()
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=None, trust_env=False
            ) as http:
                yield server, task, http
        finally:
            server.should_exit = True
            await task


async def stop(server, task):
    started = asyncio.get_running_loop().time()
    server.handle_exit(signal.SIGTERM, None)
    await task
    return asyncio.get_running_loop().time() - started


def admit_turn(store, caller, device_id, turn, now_ms):
    with store.transaction() as db:
        conversation = store.chat.create_session(
            device_id, caller.agent_id, turn, turn, "fixture", now_ms / 1000, transaction=db
        )
        message = store.chat.append_message(
            conversation, "user", PROMPT, now_ms=now_ms, transaction=db
        )
        store.external_agents.admit(
            db,
            caller.agent_id,
            conversation,
            turn,
            message,
            now_ms,
            kind="message.received",
            data={"text": PROMPT, "context": "[Orbit · Ada’s Mac · text]", "attachments": []},
        )
    store.external_agents.notify()


async def test_shutdown_wakes_the_poll_and_the_returned_cursor_resumes_after_restart(
    environment, monkeypatch, capsys
):
    settings, store, _ = environment
    agent = headers(admin(environment, capsys, "add-external", "--id", "birch", "--name", "Birch"))
    owner = device(store, "Ada’s Mac")
    turn = str(uuid4())
    parked = asyncio.Event()
    # Suppress the periodic fallback check so the test exercises the wake itself.
    monkeypatch.setattr("orbit_hub.external_agents.routes.CREDENTIAL_CHECK_SECONDS", WAIT_SECONDS)
    async with running_hub(settings, monkeypatch) as (server, task, http):
        response = await http.get(EVENTS, headers=agent)
        assert response.status_code == 200 and response.json()["events"] == []
        cursor = response.json()["cursor"]
        hub_store = server.config.app.state.store
        repository = hub_store.external_agents
        read = repository.event_page

        def finish_snapshot(digest, after, now_ms):
            caller, page, end = read(digest, after, now_ms)
            if not server.should_exit:
                parked.set()
            elif not page:
                # Commit across the boundary of the empty snapshot while the old
                # hub is still open. Its returned cursor must leave this turn unread.
                admit_turn(hub_store, caller, owner["device_id"], turn, now_ms)
            return caller, page, end

        monkeypatch.setattr(repository, "event_page", finish_snapshot)
        poll = asyncio.create_task(
            http.get(EVENTS, headers=agent, params={"after": cursor, "wait": WAIT_SECONDS})
        )
        async with asyncio.timeout(WAIT_SECONDS):
            await parked.wait()
        assert not poll.done()
        elapsed = await stop(server, task)
        response = await poll
        assert elapsed < SHUTDOWN_SECONDS, (
            f"draining the parked {WAIT_SECONDS} s poll took {elapsed:.3f} s "
            f"(budget {SHUTDOWN_SECONDS} s)"
        )
        assert response.status_code == 200 and response.json()["events"] == []
        resumed_after = response.json()["cursor"]

    async with running_hub(settings, monkeypatch) as (_, _, http):
        response = await http.get(EVENTS, headers=agent, params={"after": resumed_after})
        assert response.status_code == 200
        [event] = response.json()["events"]
        assert (event["type"], event["turn_id"], event["data"]["text"]) == (
            "message.received",
            turn,
            PROMPT,
        )
