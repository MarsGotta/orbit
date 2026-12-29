"""Conversations and their messages: what the hub keeps of every chat."""

import json
from contextlib import nullcontext
from uuid import uuid4

from ..genui.validation import MAX_UI_SURFACES
from ..private_auth import canonical
from ..protocol import HubError

# The conversations `/v1/sessions` lists for a Mac, the most recent
# ones. The hub keeps every conversation ever opened and each restart opens new
# ones, so the whole list only grows.
# What it protects: the Mac that reads the list, which keeps at most 128 of
# them (`MAX_SESSIONS` in crates/orbit-daemon/src/hub.rs).
# Why 128: it is what the daemon keeps, and it is far more than the app's list
# of recent conversations shows. The two are kept equal by hand.
# What it is not: a retention limit. Nothing is deleted; the route says how
# many there are (`total`), and older conversations stay stored.
SESSION_LIST_LIMIT = 128

# One page of a conversation's messages (`GET /v1/sessions/{id}/messages`).
# What it protects: the Mac that reads it, whose HTTP reader stops at 1 MiB
# (`MAX_HUB_HTTP_BODY_BYTES`) and which passes the page on to the app inside
# one 640 KiB read (`SessionMessages`, crates/orbit-core/src/reads.rs). Why
# 512 KiB: it is what `chat.history` returned before it, and it leaves the
# daemon room for what it adds to each message. What it is not: a limit on a
# conversation. Older messages come with `next`; only a single message larger
# than a page is refused, with its size.
SESSION_MESSAGES_PAGE_BYTES = 512 * 1024
# The most messages one page decrypts: the 200 `chat.history` read, which
# brings most conversations whole in one page. The bytes are bounded apart.
SESSION_MESSAGES_PAGE_LIMIT = 200
# The bytes of a page around its messages: `{"messages":[`, `],"next":`, a
# message id, `,"total":`, a count and `,"agent_id":` with the session's agent.
# Measured as 116 with two 19-digit numbers and a 32-character agent id; 128
# leaves room.
_PAGE_ENVELOPE_BYTES = 128

_UNKNOWN_SESSION = "Session unavailable to this device"


class ChatRepository:
    def __init__(self, store):
        self.store = store

    def create_session(
        self,
        device: str,
        agent: str,
        runtime: str,
        stored: str,
        epoch: str,
        now: float,
        *,
        external_installation_id: str | None = None,
        session_id: str | None = None,
        transaction=None,
    ) -> str:
        session_id = session_id if session_id is not None else str(uuid4())
        with (
            nullcontext(transaction) if transaction is not None else self.store.transaction() as db
        ):
            self.store.ensure_capacity(1024)
            db.execute(
                "INSERT INTO sessions(id,device_id,runtime_id,stored_id,epoch,status,created,"
                "agent_id,external_installation_id) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    device,
                    runtime,
                    stored,
                    epoch,
                    "idle",
                    now,
                    agent,
                    external_installation_id,
                ),
            )
        return session_id

    def session(self, device: str | None, session_id: str) -> dict:
        """A device's binding, or an owner read (`None`) after HTTP authentication."""
        with self.store.reading() as db:
            row = db.execute(
                "SELECT * FROM sessions WHERE id=? AND (? IS NULL OR device_id=?)",
                (session_id, device, device),
            ).fetchone()
        if row is None:
            raise HubError("session_not_found", _UNKNOWN_SESSION)
        return dict(row)

    def sessions_after(
        self, device: str | None, before: str | None, limit: int = SESSION_LIST_LIMIT
    ) -> tuple[list[dict], int, str | None]:
        """One page of started conversations, newest first, after `before`.

        `None` reads the owner's conversations across paired Macs. Runtime
        callers still pass their device to select its own session bindings.

        Each row says when it started, when its last message was written (its
        start while it has none, or none with a time), how many it holds and
        its agent (None: stored before agents existed).
        """
        with self.store.reading() as db:
            anchor = None
            if before is not None:
                anchor = db.execute(
                    "SELECT created,id FROM sessions WHERE id=? AND stored_id <> ''"
                    " AND (? IS NULL OR device_id=?)",
                    (before, device, device),
                ).fetchone()
                if anchor is None:
                    raise HubError("session_not_found", _UNKNOWN_SESSION)
            created = anchor["created"] if anchor is not None else None
            # A Codex draft has no stored vendor ID until its first message.
            # The extra started row proves that another page exists.
            rows = db.execute(
                "SELECT s.id,s.created,s.agent_id,"
                " (SELECT created_at_ms FROM messages m WHERE m.session_id=s.id"
                "  ORDER BY m.id DESC LIMIT 1) AS last_ms,"
                " (SELECT COUNT(*) FROM messages m WHERE m.session_id=s.id) AS count"
                " FROM sessions s WHERE s.stored_id <> '' AND (? IS NULL OR s.device_id=?) "
                "AND (? IS NULL OR s.created < ? OR (s.created = ? AND s.id > ?)) "
                "ORDER BY s.created DESC, s.id ASC LIMIT ?",
                (device, device, before, created, created, before, limit + 1),
            ).fetchall()
            total = int(
                db.execute(
                    "SELECT COUNT(*) AS total FROM sessions WHERE stored_id <> ''"
                    " AND (? IS NULL OR device_id=?)",
                    (device, device),
                ).fetchone()["total"]
            )
        page = [
            {
                "id": row["id"],
                "created_at_ms": round(row["created"] * 1000),
                "last_at_ms": row["last_ms"]
                if row["last_ms"] is not None
                else round(row["created"] * 1000),
                "message_count": row["count"],
                "agent_id": row["agent_id"],
            }
            for row in rows[:limit]
        ]
        next_cursor = page[-1]["id"] if len(rows) > limit else None
        return page, total, next_cursor

    def discard_draft(self, db, session_id: str) -> None:
        """Discard an owned, unstarted draft in the instructions transaction."""
        # Older hubs could record a handover from a draft. Keep its destination
        # conversation and drop the origin link when that draft is discarded.
        db.execute("DELETE FROM session_handovers WHERE from_session_id=?", (session_id,))
        # The foreign key drops the encrypted instructions with the draft.
        db.execute("DELETE FROM sessions WHERE id=?", (session_id,))

    def move(self, session_id: str, device: str, read: dict, status: str) -> None:
        """The conversation becomes `device`'s, from the owner and status the
        caller `read`, now `status`, in one transaction (`runtime.ownership`).
        A conversation that changed since that read is not moved."""
        with self.store.transaction() as db:
            moved = db.execute(
                "UPDATE sessions SET device_id=?, status=? WHERE id=? AND device_id=? AND status=?",
                (device, status, session_id, read["device_id"], read["status"]),
            ).rowcount
        if moved != 1:
            raise HubError(
                "session_busy",
                "The conversation changed while another Mac was taking it; send again",
            )

    def set_status(self, session_id: str, status: str, *, transaction=None) -> None:
        with self.store.transaction() if transaction is None else nullcontext(transaction) as db:
            db.execute("UPDATE sessions SET status=? WHERE id=?", (status, session_id))

    def resume_session(
        self, device: str, session_id: str, runtime: str, stored: str, epoch: str
    ) -> None:
        with self.store.transaction() as db:
            cursor = db.execute(
                "UPDATE sessions SET runtime_id=?, stored_id=?, epoch=? WHERE device_id=? AND id=?",
                (runtime, stored, epoch, device, session_id),
            )
            if cursor.rowcount != 1:
                raise HubError("session_not_found", _UNKNOWN_SESSION)

    def append_message(
        self,
        session_id: str,
        role: str,
        text: str,
        *,
        now_ms: int,
        kind: str = "text",
        duration_ms: int | None = None,
        client_id: str | None = None,
        attachments: list[str] | tuple[str, ...] = (),
        work: dict | None = None,
        ui_action: dict | None = None,
        transaction=None,
    ) -> int:
        """Append one message; `attachments`, the ids its turn named, are bound
        to it in the same transaction (`AttachmentRepository.bind`). `work` is
        an answer's summary of its turn (`runtime.work`), encrypted beside it:
        what a tool used can name the user's things. An existing transaction
        can also commit a dispatch or output receipt with this message."""
        encoded = text.encode()
        summary = None if work is None else json.dumps(work, ensure_ascii=False).encode()
        action = None if ui_action is None else canonical(ui_action)
        with self.store.transaction() if transaction is None else nullcontext(transaction) as db:
            self.store.ensure_capacity(
                len(encoded) + len(summary or b"") + len(action or b"") + 256
            )
            cursor = db.execute(
                "INSERT INTO messages(session_id,role,body,created_at_ms,kind,duration_ms,"
                "client_id,work,ui_action) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    role,
                    self._seal_text(session_id, role, encoded),
                    now_ms,
                    kind,
                    duration_ms,
                    client_id,
                    None
                    if summary is None
                    else self.store.encrypt(summary, f"message-work:{session_id}"),
                    None
                    if action is None
                    else self.store.encrypt(action, f"message-ui-action:{session_id}:{client_id}"),
                ),
            )
            if attachments:
                self.store.attachments.bind(db, session_id, cursor.lastrowid, list(attachments))
            return cursor.lastrowid

    def _seal_text(self, session_id: str, role: str, body: bytes) -> bytes:
        return self.store.encrypt(body, f"message:{session_id}:{role}")

    def _open_text(self, session_id: str, role: str, body: bytes) -> str:
        return self.store.decrypt(body, f"message:{session_id}:{role}").decode()

    def answer_text(self, db, session_id: str, message_id: int) -> str:
        row = db.execute(
            "SELECT body,role FROM messages WHERE session_id=? AND id=?",
            (session_id, message_id),
        ).fetchone()
        return self._open_text(session_id, row["role"], row["body"])

    def emit_ui(
        self, session_id: str, user_message_id: int, surface: dict, now_ms: int, *, transaction=None
    ):
        """Keep the surface before publishing. The admitted user row names one answer."""
        fallback = surface["fallback"].encode()
        with self.store.transaction() if transaction is None else nullcontext(transaction) as db:
            prior = db.execute(
                "SELECT id, ui FROM messages WHERE session_id=? AND ui_turn=?",
                (session_id, user_message_id),
            ).fetchone()
            context = f"message-ui:{session_id}:{user_message_id}"
            if prior is not None:
                saved = json.loads(self.store.decrypt(prior["ui"], context))
                if (
                    canonical(saved["spec"]) != canonical(surface["spec"])
                    or saved["fallback"] != surface["fallback"]
                ):
                    raise HubError(
                        "ui_surfaces",
                        f"The response would have {MAX_UI_SURFACES + 1} surfaces, maximum {MAX_UI_SURFACES}; keep the accepted surface and answer in text",
                        409,
                        numbers={"surfaces": MAX_UI_SURFACES + 1, "max_surfaces": MAX_UI_SURFACES},
                    )
                return prior["id"], saved, False
            ui = json.dumps(surface, ensure_ascii=False, separators=(",", ":")).encode()
            self.store.ensure_capacity(len(fallback) + len(ui) + 256)
            cursor = db.execute(
                "INSERT INTO messages(session_id,role,body,created_at_ms,ui_turn,ui)"
                " VALUES (?,'assistant',?,?,?,?)",
                (
                    session_id,
                    self._seal_text(session_id, "assistant", fallback),
                    now_ms,
                    user_message_id,
                    self.store.encrypt(ui, context),
                ),
            )
            return cursor.lastrowid, surface, True

    def action_surface(self, session_id: str, message_id: str) -> dict | None:
        with self.store.reading() as db:
            row = db.execute(
                "SELECT ui_turn, ui FROM messages WHERE session_id=? AND id=? AND role='assistant'",
                (session_id, message_id),
            ).fetchone()
        if row is None or row["ui"] is None:
            return None
        return json.loads(
            self.store.decrypt(row["ui"], f"message-ui:{session_id}:{row['ui_turn']}")
        )

    def action_receipt(self, device: str, session_id: str, submission: str) -> dict | None:
        """Recover the same receipt even if the hub stopped after saving the row."""
        with self.store.reading() as db:
            row = db.execute(
                "SELECT messages.id FROM messages JOIN sessions ON sessions.id=messages.session_id"
                " WHERE sessions.device_id=? AND messages.session_id=? AND client_id=?"
                " AND messages.ui_action IS NOT NULL",
                (device, session_id, submission),
            ).fetchone()
        return None if row is None else {"session_id": session_id, "message_id": str(row["id"])}

    def finish_ui_answer(
        self,
        session_id: str,
        user_message_id: int,
        text: str,
        work: dict | None,
        *,
        transaction=None,
    ):
        """Finish the durable UI message with the text and work of the same turn."""
        with self.store.transaction() if transaction is None else nullcontext(transaction) as db:
            row = db.execute(
                "SELECT id, ui FROM messages WHERE session_id=? AND ui_turn=?",
                (session_id, user_message_id),
            ).fetchone()
            if row is None:
                return None
            context = f"message-ui:{session_id}:{user_message_id}"
            fallback = json.loads(self.store.decrypt(row["ui"], context))["fallback"]
            visible = f"{text}\n\n{fallback}" if text.strip() and text != fallback else fallback
            body = visible.encode()
            summary = None if work is None else json.dumps(work, ensure_ascii=False).encode()
            if text.strip() or summary:
                self.store.ensure_capacity(len(body) + len(summary or b"") + 256)
                db.execute(
                    "UPDATE messages SET body=?,work=? WHERE id=?",
                    (
                        self._seal_text(session_id, "assistant", body),
                        None
                        if summary is None
                        else self.store.encrypt(summary, f"message-work:{session_id}"),
                        row["id"],
                    ),
                )
            return row["id"], visible

    def session_messages(
        self,
        device: str | None,
        session_id: str,
        before: int | None,
        limit: int,
        include_ui: bool = False,
    ) -> dict:
        """One page of a conversation, oldest first, ending before `before`.

        Newest messages first fill the page up to `limit` and
        `SESSION_MESSAGES_PAGE_BYTES` of JSON, whole; `next` reads the ones
        before and `total` counts the conversation's. Passing a device scopes
        runtime access to it; `None` is an authenticated owner read across Macs.
        `agent_id` is the session's
        (None: stored before agents existed).
        """
        session = self.session(device, session_id)
        budget = SESSION_MESSAGES_PAGE_BYTES - _PAGE_ENVELOPE_BYTES
        messages: list[dict] = []
        with self.store.reading() as db:
            # Sizes first: a long conversation never decrypts more than a page.
            total = db.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id=?", (session_id,)
            ).fetchone()[0]
            # Whether the hub keeps a voice note's audio (`voice_notes.py`).
            rows = db.execute(
                "SELECT id,role,length(body) AS size,created_at_ms,kind,duration_ms,client_id,"
                " EXISTS(SELECT 1 FROM voice_note_audio a WHERE a.message_id=messages.id)"
                " AS audio_stored"
                " FROM messages WHERE session_id=? AND (? IS NULL OR id < ?)"
                " ORDER BY id DESC LIMIT ?",
                (session_id, before, before, limit + 1),
            ).fetchall()
            # Each message's attachments, listed (not their content).
            attached = self.store.attachments.of_messages(db, [row["id"] for row in rows[:limit]])
            for row in rows[:limit]:
                message = self._message(db, session_id, row, attached, include_ui)
                # As the route writes it (FastAPI: compact, UTF-8), plus its comma.
                size = (
                    len(json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode()) + 1
                )
                if size > budget:
                    if not messages:
                        raise HubError(
                            "session_message_too_large",
                            "A conversation message does not fit in one page",
                            numbers={
                                "bytes": size,
                                "max_bytes": SESSION_MESSAGES_PAGE_BYTES - _PAGE_ENVELOPE_BYTES,
                            },
                        )
                    break
                messages.append(message)
                budget -= size
        older = len(messages) < len(rows)
        messages.reverse()
        return {
            "messages": messages,
            "next": messages[0]["id"] if older and messages else None,
            "total": total,
            "agent_id": session["agent_id"],
        }

    def _message(self, db, session_id: str, row, attached: dict, include_ui: bool) -> dict:
        """One stored message as the page carries it, decrypted."""
        body, work = db.execute(
            "SELECT body, work FROM messages WHERE id=?", (row["id"],)
        ).fetchone()
        message = {
            "id": row["id"],
            "role": row["role"],
            "text": self._open_text(session_id, row["role"], body),
            "at_ms": row["created_at_ms"],
            "kind": row["kind"],
        }
        if row["duration_ms"] is not None:
            message["duration_ms"] = row["duration_ms"]
        if row["kind"] == "voice":
            message["audio_stored"] = bool(row["audio_stored"])
        if row["client_id"] is not None:
            message["client_id"] = row["client_id"]
        if row["id"] in attached:
            message["attachments"] = attached[row["id"]]
        if work is not None:
            message["work"] = json.loads(self.store.decrypt(work, f"message-work:{session_id}"))
        if include_ui:
            turn, ui, action = db.execute(
                "SELECT ui_turn, ui, ui_action FROM messages WHERE id=?", (row["id"],)
            ).fetchone()
            if ui is not None:
                message["ui"] = json.loads(
                    self.store.decrypt(ui, f"message-ui:{session_id}:{turn}")
                )
            if action is not None:
                message["ui_action"] = json.loads(
                    self.store.decrypt(action, f"message-ui-action:{session_id}:{row['client_id']}")
                )
        return message
