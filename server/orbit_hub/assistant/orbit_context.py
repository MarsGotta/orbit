"""Owner-supplied preferences and one conversation's current instructions."""

from contextvars import ContextVar
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..errors import HubError

# Both are repeated with every model request. 256 bytes fits a short tone
# description; 4 KiB fits several paragraphs about the person. The separate
# 4 KiB conversation allowance reserves room for this chat's instructions.
# These limits protect model context, independently of messages and skills.
MAX_TONE_BYTES = 256
MAX_ABOUT_YOU_BYTES = 4 * 1024
MAX_CONVERSATION_INSTRUCTIONS_BYTES = 4 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversation_preferences (
    id INTEGER PRIMARY KEY CHECK(id = 1), body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS conversation_instructions (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    body BLOB NOT NULL);
"""
_PREFERENCES_CONTEXT = "conversation-preferences"

# Bound to the admitted turn. Vendor and model tasks inherit the value when
# they start, even if a different turn changes the owner's settings.
current_orbit_instructions: ContextVar[str] = ContextVar("orbit_turn_instructions", default="")


class Preferences(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)

    language: Literal["auto", "en", "es"]
    tone: str
    about_you: str


class ConversationInstructions(BaseModel):
    model_config = Preferences.model_config

    text: str
    # Match chat.send: real IDs fit in 32 characters and 80 bounds what a
    # refusal for an unknown agent can echo back to the Mac.
    draft_agent_id: str | None = Field(default=None, min_length=1, max_length=80)


_DEFAULT_PREFERENCES = Preferences(language="auto", tone="", about_you="")


def check_size(field: str, text: str, limit: int) -> None:
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise HubError(
            "invalid_conversation_context", f"{field} is not valid UTF-8", numbers={"field": field}
        ) from None
    if size > limit:
        raise HubError(
            "conversation_context_too_large",
            f"{field} is {size} bytes; maximum {limit}",
            413,
            {"field": field, "bytes": size, "max_bytes": limit},
        )


def read_preferences(store, db) -> Preferences:
    row = db.execute("SELECT body FROM conversation_preferences WHERE id=1").fetchone()
    if row is None:
        return _DEFAULT_PREFERENCES
    return Preferences.model_validate_json(store.decrypt(row["body"], _PREFERENCES_CONTEXT))


def write_preferences(store, device: str, preferences: Preferences) -> None:
    data = preferences.model_dump_json().encode("utf-8")
    with store.transaction() as db:
        _active(store, device)
        store.ensure_capacity(len(data))
        db.execute(
            "INSERT INTO conversation_preferences(id,body) VALUES(1,?)"
            " ON CONFLICT(id) DO UPDATE SET body=excluded.body",
            (store.encrypt(data, _PREFERENCES_CONTEXT),),
        )


def read_instructions(store, db, session: str) -> str:
    row = db.execute(
        "SELECT body FROM conversation_instructions WHERE session_id=?", (session,)
    ).fetchone()
    if row is None:
        return ""
    return store.decrypt(row["body"], f"conversation-instructions:{session}").decode("utf-8")


def write_instructions(store, device: str, session: str, text: str, draft_agent, now) -> None:
    with store.transaction() as db:
        _active(store, device)
        if draft_agent is None:
            # Any paired Mac sets a conversation's instructions; a Codex
            # draft, which is no conversation yet, stays its Mac's.
            binding = store.chat.session(None, session)
            if not binding["stored_id"]:
                store.chat.session(device, session)
                if not text:
                    store.chat.discard_draft(db, session)
                    return
        else:
            _save_draft(store, db, device, session, draft_agent, text, now)
        if not text.strip():
            db.execute("DELETE FROM conversation_instructions WHERE session_id=?", (session,))
            return
        data = text.encode("utf-8")
        store.ensure_capacity(len(data))
        db.execute(
            "INSERT INTO conversation_instructions(session_id,body) VALUES(?,?)"
            " ON CONFLICT(session_id) DO UPDATE SET body=excluded.body",
            (session, store.encrypt(data, f"conversation-instructions:{session}")),
        )


def _save_draft(store, db, device, session, draft_agent, text, now):
    # A Mac chooses the draft ID once so retrying the PUT cannot create another chat.
    try:
        draft_id = UUID(session)
        if draft_id.version != 4 or str(draft_id) != session:
            raise ValueError
    except ValueError:
        raise HubError(
            "invalid_conversation_context", "A draft needs a UUIDv4 conversation ID"
        ) from None
    if not text:
        raise HubError("invalid_conversation_context", "A draft needs non-empty instructions")
    row = db.execute(
        "SELECT device_id, agent_id, stored_id FROM sessions WHERE id=?", (session,)
    ).fetchone()
    if row is None:
        store.chat.create_session(
            device, draft_agent, "", "", "", now(), session_id=session, transaction=db
        )
    elif row["device_id"] != device or row["agent_id"] != draft_agent:
        raise HubError("session_not_found", "That conversation is unavailable")
    elif row["stored_id"]:
        raise HubError(
            "conversation_started", "This draft has already started a Codex conversation", 409
        )


def _active(store, device: str) -> None:
    if not store.devices.is_active(device):
        raise HubError("revoked", "Device revoked")


def turn_system_prompt(store, db, session: str | None) -> str:
    preferences = read_preferences(store, db)
    instructions = read_instructions(store, db, session) if session is not None else ""
    notes = []
    if preferences.language != "auto":
        language = {"en": "English", "es": "Spanish"}[preferences.language]
        notes.append(f"Reply in {language}.")
    if preferences.tone.strip():
        notes.append(f"Tone: {preferences.tone}")
    if preferences.about_you.strip():
        notes.append(f"About the person: {preferences.about_you}")
    sections = []
    if notes:
        sections.append("The person's preferences in Orbit:\n" + "\n".join(notes))
    if instructions:
        sections.append(f"Instructions for this conversation:\n{instructions}")
    if not sections:
        return ""
    return "\n\n".join(["Apply these alongside your existing personality and skills.", *sections])
