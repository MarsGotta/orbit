"""HTTP and the recovery record for claimed Orbit turns."""

import asyncio
import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

# A five-second long poll releases the hub's single mailbox slot promptly when
# a gateway is replaced. Allow five additional seconds for the HTTP exchange.
POLL_SECONDS = 5
# This bounds retained text per turn at the API's published character ceiling.
TEXT_CHARS = 32_000
# The API stops adding progress records at this count. Keep the final reply independent.
PROGRESS_UPDATES = 4096


def key():
    return str(uuid4())


def hub_origin(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("Invalid Orbit hub origin") from None
    local = parts.scheme == "http" and parts.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    if (
        (parts.scheme != "https" and not local)
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Use an HTTPS or loopback HTTP Orbit hub origin")
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    suffix = f":{port}" if port and not (parts.scheme == "https" and port == 443) else ""
    return f"{parts.scheme}://{host}{suffix}"


class OrbitError(Exception):
    def __init__(self, code, *, status=None, facts=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.facts = facts or {}


class Hub:
    def __init__(self, url, token):
        self.origin = hub_origin(url)
        # httpx never follows redirects here, and ambient proxies cannot receive the credential.
        self.options = {
            "base_url": self.origin + "/v1/agents/",
            "headers": {"Authorization": f"Bearer {token}"},
            "trust_env": False,
        }
        self.polling = httpx.AsyncClient(**self.options, timeout=POLL_SECONDS + 5)
        self.tools = httpx.Client(**self.options)

    async def close(self):
        await self.polling.aclose()
        self.tools.close()

    async def request(self, path, *, body=None, request_key=None, params=None):
        headers = {"Idempotency-Key": request_key} if request_key else None
        try:
            response = await self.polling.request(
                "GET" if body is None else "POST",
                path,
                json=body,
                params=params,
                headers=headers,
            )
        except httpx.RequestError:
            raise OrbitError("hub_connection_lost") from None
        return _decoded(response)

    def invoke(self, name, attempt, arguments, action_key=None):
        headers = {"Idempotency-Key": action_key} if action_key else None
        try:
            response = self.tools.post(
                f"tools/{name}",
                json={
                    "conversation_id": attempt.conversation,
                    "turn_id": attempt.turn,
                    "grant": attempt.grant,
                    "arguments": arguments,
                },
                headers=headers,
                # The hub waits for device replies. A lost HTTP response to a Mac action
                # is uncertain and this handler never automatically repeats the effect.
                timeout=30,
            )
        except httpx.RequestError:
            raise OrbitError(
                "orbit_action_outcome_unknown" if headers else "hub_connection_lost"
            ) from None
        return _decoded(response)


def _decoded(response):
    try:
        data = response.json()
    except ValueError:
        raise OrbitError("invalid_hub_response", status=response.status_code) from None
    if response.is_success and isinstance(data, dict):
        return data
    code = data.get("code", "") if isinstance(data, dict) else ""
    if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code):
        code = "invalid_hub_response"
    details = data.get("refusal", {}) if isinstance(data, dict) else {}
    facts = {name: value for name, value in details.items() if type(value) in (int, float)}
    raise OrbitError(code, status=response.status_code, facts=facts)


@dataclass
class Attempt:
    event: str
    conversation: str
    turn: str
    claim_key: str
    chat: str
    grant: str = field(default="", repr=False)
    final: str = field(default="", repr=False)
    progress: str = field(default="", repr=False)
    sequence: int = 0
    active: bool = True
    cancelled: bool = False
    inflight_decisions: dict = field(default_factory=dict)
    receipt_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    interactions: dict = field(default_factory=dict)

    @property
    def path(self):
        return f"conversations/{self.conversation}/turns/{self.turn}"


class Journal:
    """Persist only opaque identifiers and claim idempotency keys."""

    def __init__(self, folder: Path, namespace: str):
        folder.mkdir(mode=0o700, exist_ok=True)
        self.path = folder / f"{namespace}.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS attempts (
                event TEXT PRIMARY KEY, conversation TEXT, turn TEXT, claim_key TEXT,
                running BOOLEAN NOT NULL DEFAULT 0
            )"""
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS effects (event TEXT NOT NULL, action_key TEXT PRIMARY KEY)"
        )
        self.db.commit()

    def reserve_effect(self, event):
        action_key = key()
        # Tool callbacks run on Hermes worker threads. Keep SQLite connections
        # on the owning thread and commit the key before transmitting the call.
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute("INSERT INTO effects VALUES (?, ?)", (event, action_key))
        finally:
            db.close()
        return action_key

    def prepare(self, event, conversation, turn):
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO attempts VALUES (?, ?, ?, ?, 0)",
                (event, conversation, turn, key()),
            )
        return self.db.execute(
            "SELECT claim_key, running FROM attempts WHERE event = ?", (event,)
        ).fetchone()

    def started(self, event):
        with self.db:
            self.db.execute("UPDATE attempts SET running = 1 WHERE event = ?", (event,))

    def remove(self, event):
        with self.db:
            self.db.execute("DELETE FROM attempts WHERE event = ?", (event,))
            self.db.execute("DELETE FROM effects WHERE event = ?", (event,))

    def pending(self):
        return self.db.execute(
            "SELECT event, conversation, turn, claim_key, running FROM attempts"
        ).fetchall()


def tool_body(error):
    return json.dumps({"error": error.code, "status": error.status, **error.facts})
