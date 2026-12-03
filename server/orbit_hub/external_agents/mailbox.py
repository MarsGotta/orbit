"""Encrypted, ordered turn events. A page is a view, not an execution claim."""

import base64
import binascii
import hmac
import json
from uuid import uuid4

from ..assistant.orbit_context import turn_system_prompt
from ..errors import HubError
from .identity import authenticate
from .protocol import EVENTS_READ, PAGE_BYTES, PAGE_EVENTS, RETENTION_SECONDS, VERSION


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def opaque(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class Mailbox:
    def __init__(self, store, key: bytes):
        self.store, self.key = store, key

    def sign(self, value) -> bytes:
        return hmac.digest(self.key, encode(value), "sha256")

    def cursor(self, installation: str, seq: int, issued_ms: int) -> str:
        data = seq.to_bytes(8, "big") + issued_ms.to_bytes(8, "big", signed=True)
        return opaque(data + self.sign(["cursor", installation, seq, issued_ms]))

    def after(self, installation: str, cursor: str, now_ms: int) -> int:
        try:
            if len(cursor) == 64:
                raw = base64.b64decode(cursor, altchars=b"-_", validate=True)
                seq = int.from_bytes(raw[:8], "big")
                issued_ms = int.from_bytes(raw[8:16], "big", signed=True)
                if hmac.compare_digest(self.cursor(installation, seq, issued_ms), cursor):
                    age = (now_ms - issued_ms) // 1000
                    if age >= RETENTION_SECONDS:
                        raise HubError(
                            "cursor_expired",
                            "The cursor has expired; poll without after",
                            410,
                            {"age_seconds": age, "retention_seconds": RETENTION_SECONDS},
                        )
                    return seq
        except (ValueError, binascii.Error):
            pass
        raise HubError("cursor_invalid", "The cursor does not belong to this installation", 400)

    def append(self, db, agent_id, conversation, turn, kind, data) -> int:
        event_id = str(uuid4())
        seq = db.execute(
            "UPDATE external_installations SET seq=seq+1 WHERE agent_id=? RETURNING seq",
            (agent_id,),
        ).fetchone()[0]
        envelope = {
            "version": VERSION,
            "event_id": event_id,
            "seq": seq,
            "type": kind,
            "conversation_id": conversation,
            "turn_id": turn,
            "data": data,
        }
        if kind in {"message.received", "ui.action"}:
            envelope["orbit_context"] = {
                "version": 1,
                "system_prompt": turn_system_prompt(self.store, db, conversation),
            }
        body = encode(envelope)
        # A 256 KiB page must always be able to carry one event and its signed
        # cursor. Use the actual envelope size, including JSON punctuation.
        size = len(self.pack(self.cursor("", 0, 0), [body]))
        if size > PAGE_BYTES:
            raise HubError(
                "event_too_large",
                "The turn cannot fit in an agent event page",
                413,
                {"bytes": size, "max_bytes": PAGE_BYTES},
            )
        self.store.ensure_capacity(len(body) + 256)
        db.execute(
            "INSERT INTO external_events(agent_id,seq,event_id,type,conversation_id,turn_id,body)"
            " VALUES(?,?,?,?,?,?,?)",
            (
                agent_id,
                seq,
                event_id,
                kind,
                conversation,
                turn,
                self.store.encrypt(body, f"external-event:{event_id}"),
            ),
        )

        return seq

    @staticmethod
    def pack(cursor, events):
        return b'{"cursor":"' + cursor.encode("ascii") + b'","events":[' + b",".join(events) + b"]}"

    def page(self, digest, cursor: str | None, now_ms: int):
        # One snapshot ties scope, cursor state and event selection together.
        with self.store.read_snapshot() as db:
            identity = authenticate(db, digest, EVENTS_READ)
            latest = db.execute(
                "SELECT seq FROM external_installations WHERE agent_id=?",
                (identity.agent_id,),
            ).fetchone()[0]
            after = (
                self.after(identity.installation_id, cursor, now_ms) if cursor is not None else 0
            )
            cutoff = now_ms - RETENTION_SECONDS * 1000
            end = self.cursor(identity.installation_id, latest, now_ms)
            page, last = [], end
            rows = db.execute(
                "SELECT e.seq,e.event_id,e.body FROM external_events e"
                " JOIN external_turns t USING (conversation_id,turn_id)"
                " JOIN sessions s ON s.id=t.conversation_id"
                " JOIN devices d ON d.id=s.device_id"
                " WHERE e.agent_id=? AND e.seq>? AND d.revoked=0"
                " AND s.agent_id=e.agent_id AND ((e.type IN ('message.received','ui.action')"
                " AND t.claim_key IS NULL"
                " AND t.closed_ms IS NULL AND t.cancelled_ms IS NULL)"
                " OR (e.type='turn.cancel_requested' AND (t.closed_ms IS NULL OR t.closed_ms>?))"
                " OR (e.type IN ('approval.responded','clarification.responded')"
                " AND t.closed_ms IS NULL AND t.cancelled_ms IS NULL"
                " AND t.claim_generation=? AND EXISTS (SELECT 1 FROM external_interactions i"
                " WHERE i.conversation_id=e.conversation_id AND i.turn_id=e.turn_id"
                " AND i.decision_seq=e.seq)))"
                " ORDER BY e.seq LIMIT ?",
                (identity.agent_id, after, cutoff, identity.generation, PAGE_EVENTS + 1),
            )
            for row in rows:
                item = self.store.decrypt(row["body"], f"external-event:{row['event_id']}")
                if len(page) == PAGE_EVENTS or len(self.pack(end, [*page, item])) > PAGE_BYTES:
                    break
                page.append(item)
                last = self.cursor(identity.installation_id, row["seq"], now_ms)
            else:
                last = end
        return identity, page, last

    def expire(self, now_ms):
        cutoff = now_ms - RETENTION_SECONDS * 1000
        with self.store.transaction() as db:
            db.execute("DELETE FROM external_turns WHERE closed_ms<=?", (cutoff,))
