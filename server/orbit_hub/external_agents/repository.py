"""Transactional turn assignment, claim and publication for agents-v1."""

import asyncio
import hmac
import json
from dataclasses import dataclass
from uuid import uuid4

from ..errors import HubError
from ..genui import ACCESS_GROUP
from ..genui.turn import UI_TURN_TTL_SECONDS
from ..genui.validation import make_surface
from ..turns import INTERRUPT_DEADLINE_SECONDS, TurnState, advance
from . import identity
from .interactions import Applied, Card, Interactions
from .mailbox import Mailbox, encode, opaque
from .protocol import (
    EVENTS_READ,
    OPEN_TURNS,
    PROGRESS_WRITES,
    Approval,
    Clarification,
    Finished,
    InteractionReceipt,
    Message,
    UiPublish,
    output_permission,
)


@dataclass(frozen=True)
class Published:
    receipt: dict
    text: str | None = None
    fresh: bool = False
    first_text: bool = False
    ui_message_id: int | None = None
    interaction: Card | Applied | None = None


class ExternalAgents:
    def __init__(self, store, key: bytes):
        self.store = store
        self.mailbox = Mailbox(store, key)
        self._changed = None
        self.interactions = Interactions(store, self.mailbox)

    def change_event(self) -> asyncio.Event:
        if self._changed is None:
            self._changed = asyncio.Event()
        return self._changed

    def notify(self) -> None:
        if self._changed is not None:
            self._changed.set()
            self._changed = None

    def roster(self):
        with self.store.reading() as db:
            return [
                tuple(row)
                for row in db.execute(
                    "SELECT agent_id,name FROM external_installations"
                    " WHERE attached_hermes=0 ORDER BY rowid"
                )
            ]

    def authenticate(self, digest, permission=None):
        with self.store.reading() as db:
            return identity.authenticate(db, digest, permission)

    def event_page(self, digest, cursor, now_ms):
        return self.mailbox.page(digest, cursor, now_ms)

    def require_installation(self, agent_id, now_ms, pinned=None) -> str:
        with self.store.reading() as db:
            return _require_installation(db, agent_id, now_ms, pinned)

    def has_attached_hermes(self, agent_id: str) -> bool:
        with self.store.reading() as db:
            return (
                db.execute(
                    "SELECT 1 FROM external_installations WHERE agent_id=? AND attached_hermes=1",
                    (agent_id,),
                ).fetchone()
                is not None
            )

    def admit(self, db, agent_id, conversation, turn, user_message_id, now_ms, *, kind, data):
        pinned = db.execute(
            "SELECT external_installation_id FROM sessions WHERE id=?", (conversation,)
        ).fetchone()[0]
        _require_installation(db, agent_id, now_ms, pinned)
        active = db.execute(
            "SELECT count(*) FROM external_turns WHERE agent_id=? AND closed_ms IS NULL",
            (agent_id,),
        ).fetchone()[0]
        if active >= OPEN_TURNS:
            raise HubError(
                "mailbox_full",
                f"The installation has {active} open turns; maximum {OPEN_TURNS}",
                429,
                {"count": active, "max": OPEN_TURNS},
            )
        db.execute(
            "INSERT INTO external_turns(conversation_id,turn_id,agent_id) VALUES(?,?,?)",
            (conversation, turn, agent_id),
        )
        db.execute(
            "INSERT INTO external_turn_origins(conversation_id,turn_id,user_message_id,admitted_ms)"
            " VALUES(?,?,?,?)",
            (conversation, turn, user_message_id, now_ms),
        )
        self.mailbox.append(db, agent_id, conversation, turn, kind, data)

    def active_turns(self, device: str) -> dict[str, str]:
        with self.store.reading() as db:
            return dict(
                db.execute(
                    "SELECT t.conversation_id,t.turn_id FROM external_turns t"
                    " JOIN sessions s ON s.id=t.conversation_id"
                    " WHERE s.device_id=? AND t.closed_ms IS NULL",
                    (device,),
                )
            )

    def assignment(self, identity_, conversation, turn):
        with self.store.reading() as db:
            return _assigned(db, identity_.agent_id, conversation, turn)["device_id"]

    def claim(self, digest, conversation, turn, key):
        with self.store.transaction() as db:
            caller = identity.authenticate(db, digest, EVENTS_READ)
            row = _assigned(db, caller.agent_id, conversation, turn)
            if row["claim_key"] == key and row["claim_generation"] == caller.generation:
                return self._claim_receipt(caller, conversation, turn, key)
            if row["claim_key"] is not None and row["claim_generation"] != caller.generation:
                raise _substituted(row)
            _open(row)
            if row["claim_key"] is not None:
                raise _substituted(row)
            db.execute(
                "UPDATE external_turns SET claim_key=?,claim_generation=?"
                " WHERE conversation_id=? AND turn_id=?",
                (key, caller.generation, conversation, turn),
            )
            return self._claim_receipt(caller, conversation, turn, key)

    def _claim_receipt(self, caller, conversation, turn, key):
        return {
            "grant": self._grant(caller, conversation, turn, key),
            "generation": caller.generation,
        }

    def _grant(self, caller, conversation, turn, key):
        return opaque(
            self.mailbox.sign(
                ["grant", caller.installation_id, conversation, turn, caller.generation, key]
            )
        )

    def assigned_attempt(self, db, digest, conversation, turn, grant, *, receipt_only=False):
        caller = identity.authenticate(db, digest, EVENTS_READ)
        row = _assigned(db, caller.agent_id, conversation, turn)
        self._verify_grant(caller, row, grant)
        if not receipt_only:
            _open(row)
        return caller, row

    def _verify_grant(self, caller, row, grant):
        if row["claim_generation"] != caller.generation or not hmac.compare_digest(
            self._grant(caller, row["conversation_id"], row["turn_id"], row["claim_key"]), grant
        ):
            raise _substituted(row)

    def publish(self, digest, conversation, turn, key, output, now_ms: int) -> Published:
        with self.store.transaction() as db:
            caller = identity.authenticate(db, digest)
            identity.require(caller.permissions, output_permission(output))
            row = _assigned(db, caller.agent_id, conversation, turn)
            self._verify_grant(caller, row, output.grant)
            fingerprint = self.mailbox.sign(
                ["output", output.model_dump(exclude={"grant"}, exclude_unset=True)]
            ).hex()
            old = db.execute(
                "SELECT digest,body,remaining_questions FROM external_receipts"
                " WHERE conversation_id=? AND turn_id=? AND key=?",
                (conversation, turn, key),
            ).fetchone()
            context = f"external-receipt:{conversation}:{turn}:{key}"
            if old is not None:
                if not hmac.compare_digest(old["digest"], fingerprint):
                    raise HubError("idempotency_collision", "The key names a different output", 409)
                receipt = json.loads(old["body"])
                if old["remaining_questions"] is not None:
                    receipt["remaining"] = json.loads(
                        self.store.decrypt(old["remaining_questions"], context)
                    )
                return Published(receipt)
            _open(
                row, allow_cancelled=isinstance(output, Finished) and output.status == "cancelled"
            )
            receipt = {"output_id": str(uuid4()), "type": output.type}
            accepted = self._apply_output(db, row, output, receipt, now_ms)
            body = {name: value for name, value in receipt.items() if name != "remaining"}
            remaining = (
                self.store.encrypt(encode(receipt["remaining"]), context)
                if isinstance(output, InteractionReceipt)
                else None
            )
            db.execute(
                "INSERT INTO external_receipts(conversation_id,turn_id,key,digest,body,"
                " remaining_questions) VALUES(?,?,?,?,?,?)",
                (conversation, turn, key, fingerprint, json.dumps(body), remaining),
            )
            return accepted

    def publish_tool_ui(
        self, digest, conversation, turn, output: UiPublish, now_ms: int
    ) -> Published:
        with self.store.transaction() as db:
            caller, row = self.assigned_attempt(db, digest, conversation, turn, output.grant)
            identity.require(caller.permissions, f"tools:{ACCESS_GROUP}")
            return self._publish_ui(db, row, output, {}, now_ms, reuse_existing=True)

    def _apply_output(self, db, row, output, receipt, now_ms):
        target = (row["conversation_id"], row["turn_id"])
        # Reserve even for progress and finish, whose compact receipts otherwise
        # bypass the same storage ceiling used by chat messages.
        self.store.ensure_capacity(512)
        if isinstance(output, InteractionReceipt):
            applied = self.interactions.apply(db, target, output, receipt)
            self.store.ensure_capacity(len(encode(receipt)) + 256)
            return Published(receipt, fresh=True, interaction=applied)
        if isinstance(output, Finished):
            self._close(db, row, output.status, now_ms, self._seal_cause(row, output.cause))
            receipt["status"] = output.status
            return Published(receipt, self._final_text(db, row), fresh=True)
        if isinstance(output, (Approval, Clarification)):
            request_id = receipt["output_id"]
            card = self.interactions.request(db, target, request_id, output)
            receipt["request_id"] = request_id
            return Published(receipt, fresh=True, interaction=card)
        if isinstance(output, UiPublish):
            return self._publish_ui(db, row, output, receipt, now_ms)
        if row["message_id"] is not None:
            raise _message_published()
        if isinstance(output, Message):
            text = self._save_message(db, target, output, receipt, now_ms)
        else:
            text = self._progress(db, target, row, output, receipt)
        return Published(receipt, text, fresh=True, first_text=row["progress_count"] == 0)

    def _save_message(self, db, target, output, receipt, now_ms):
        if not output.text:
            raise HubError("message_empty", "A final message must contain text", 422)
        origin = _origin(db, target)
        merged = (
            self.store.chat.finish_ui_answer(
                target[0], origin["user_message_id"], output.text, None, transaction=db
            )
            if origin is not None and origin["ui_message_id"] is not None
            else None
        )
        if merged is None:
            message_id = self.store.chat.append_message(
                target[0],
                "assistant",
                output.text,
                now_ms=now_ms,
                transaction=db,
            )
            text = output.text
        else:
            message_id, text = merged
        db.execute(
            "UPDATE external_turns SET message_id=? WHERE conversation_id=? AND turn_id=?",
            (message_id, *target),
        )
        receipt["message_id"] = str(message_id)
        return text

    def _publish_ui(self, db, row, output, receipt, now_ms, *, reuse_existing=False):
        target = (row["conversation_id"], row["turn_id"])
        origin = _origin(db, target)
        if row["message_id"] is not None and (
            not reuse_existing or origin is None or origin["ui_message_id"] is None
        ):
            raise _message_published()
        if origin is None:
            raise HubError(
                "ui_turn_origin_missing",
                "This turn predates surface publication; answer in text",
                409,
            )
        age_ms = now_ms - origin["admitted_ms"]
        if age_ms >= UI_TURN_TTL_SECONDS * 1000:
            raise HubError(
                "ui_turn_expired",
                "The surface publication window has ended; answer in text",
                409,
                {"age_ms": age_ms, "ttl_seconds": UI_TURN_TTL_SECONDS},
            )
        surface = make_surface(output.spec, output.fallback)
        message_id, stored, inserted = self.store.chat.emit_ui(
            target[0], origin["user_message_id"], surface, now_ms, transaction=db
        )
        if not inserted and not reuse_existing:
            raise HubError(
                "ui_already_published",
                "The surface is already stored; reuse the original key",
                409,
                {"count": 1, "max": 1},
            )
        receipt.update(
            surface_id=stored["id"], revision=stored["revision"], message_id=str(message_id)
        )
        return Published(receipt, fresh=inserted, ui_message_id=message_id)

    def _progress(self, db, target, row, output, receipt):
        if output.seq <= row["progress_seq"]:
            raise HubError(
                "progress_out_of_order",
                "Progress sequence must increase",
                409,
                {"seq": output.seq, "last_seq": row["progress_seq"]},
            )
        if row["progress_count"] >= PROGRESS_WRITES:
            raise HubError(
                "progress_limit",
                "This turn has used its progress writes",
                429,
                {"count": row["progress_count"], "max": PROGRESS_WRITES},
            )
        db.execute(
            "UPDATE external_turns SET progress_seq=?,progress_count=progress_count+1"
            " WHERE conversation_id=? AND turn_id=?",
            (output.seq, *target),
        )
        receipt["seq"] = output.seq
        return output.text

    def _close(self, db, row, outcome, now_ms, cause=None):
        conversation, turn = row["conversation_id"], row["turn_id"]
        db.execute(
            "UPDATE external_turns SET closed_ms=?,outcome=?,cause=? WHERE conversation_id=? AND turn_id=?",
            (now_ms, outcome, cause, conversation, turn),
        )
        state = {
            "completed": TurnState.COMPLETED,
            "cancelled": TurnState.COMPLETED,
            "failed": TurnState.FAILED,
            "uncertain": TurnState.OUTCOME_UNKNOWN,
        }[outcome]
        self.store.chat.set_status(conversation, state.value, transaction=db)

    def _seal_cause(self, row, cause):
        if cause is None:
            return None
        return self.store.encrypt(
            cause.encode(),
            f"external-cause:{row['conversation_id']}:{row['turn_id']}",
        )

    def _final_text(self, db, row):
        target = (row["conversation_id"], row["turn_id"])
        message_id = row["message_id"]
        if message_id is None and (origin := _origin(db, target)) is not None:
            message_id = origin["ui_message_id"]
        return "" if message_id is None else self.store.chat.answer_text(db, target[0], message_id)

    def cancel(self, device, conversation, turn, now_ms) -> bool:
        """Return whether an executing agent still has to acknowledge Stop."""
        with self.store.transaction() as db:
            row = db.execute(
                "SELECT t.*,s.status FROM external_turns t JOIN sessions s ON s.id=t.conversation_id"
                " WHERE conversation_id=? AND turn_id=? AND s.device_id=?",
                (conversation, turn, device),
            ).fetchone()
            if row is None:
                raise HubError("stale_turn", "The turn is no longer active")
            _open(row, allow_cancelled=True)
            claimed = row["claim_key"] is not None
            if row["cancelled_ms"] is not None:
                return claimed
            db.execute(
                "UPDATE external_turns SET cancelled_ms=? WHERE conversation_id=? AND turn_id=?",
                (now_ms, conversation, turn),
            )
            self.mailbox.append(
                db, row["agent_id"], conversation, turn, "turn.cancel_requested", {}
            )
            if claimed:
                state = TurnState(row["status"])
                if state in {TurnState.SUBMITTING, TurnState.STREAMING}:
                    self.store.chat.set_status(
                        conversation, advance(state, TurnState.INTERRUPTING).value, transaction=db
                    )
            else:
                self._close(db, row, "cancelled", now_ms)
        self.notify()
        return claimed

    def change_credential(self, agent_id, *, rotate, now_ms):
        with self.store.transaction() as db:
            current = db.execute(
                "SELECT generation FROM external_installations WHERE agent_id=?",
                (agent_id,),
            ).fetchone()
            if current is None:
                raise HubError("agent_not_found", "No external installation has that id", 404)
            generation = current["generation"] + int(rotate)
            db.execute(
                "UPDATE external_installations SET generation=?,active=?,"
                " revoked_ms=CASE WHEN ? THEN NULL ELSE coalesce(revoked_ms,?) END"
                " WHERE agent_id=?",
                (generation, rotate, rotate, now_ms, agent_id),
            )
            rows = db.execute(
                "SELECT * FROM external_turns WHERE agent_id=? AND closed_ms IS NULL",
                (agent_id,),
            ).fetchall()
            for row in rows:
                if row["claim_key"] is not None:
                    self._close(
                        db, row, "uncertain", now_ms, self._seal_cause(row, "credential_changed")
                    )
                elif not rotate:
                    self._close(
                        db, row, "failed", now_ms, self._seal_cause(row, "credential_revoked")
                    )
            return identity.issue(db, agent_id, generation) if rotate else None

    def expire_stops(self, now_ms) -> bool:
        cutoff = now_ms - INTERRUPT_DEADLINE_SECONDS * 1000
        with self.store.reading() as db:
            if (
                db.execute(
                    "SELECT 1 FROM external_turns WHERE closed_ms IS NULL AND cancelled_ms<=? LIMIT 1",
                    (cutoff,),
                ).fetchone()
                is None
            ):
                return False
        with self.store.transaction() as db:
            rows = db.execute(
                "SELECT * FROM external_turns WHERE closed_ms IS NULL AND cancelled_ms<=?",
                (cutoff,),
            ).fetchall()
            for row in rows:
                self._close(db, row, "uncertain", now_ms, self._seal_cause(row, "stop_unconfirmed"))
            return bool(rows)

    def revoke_device(self, db, device, now_ms):
        rows = db.execute(
            "SELECT t.* FROM external_turns t JOIN sessions s ON s.id=t.conversation_id"
            " WHERE s.device_id=? AND t.closed_ms IS NULL",
            (device,),
        )
        for row in rows:
            outcome = "failed" if row["claim_key"] is None else "uncertain"
            self._close(db, row, outcome, now_ms, self._seal_cause(row, "device_revoked"))


def _require_installation(db, agent_id, now_ms, pinned) -> str:
    row = db.execute(
        "SELECT installation_id,active,revoked_ms FROM external_installations WHERE agent_id=?",
        (agent_id,),
    ).fetchone()
    facts = {"transport": "agents-v1", "agent_id": agent_id}
    if row is None or (pinned is not None and row["installation_id"] != pinned):
        raise HubError(
            "external_installation_missing",
            "The required agents-v1 installation is missing; the message was not sent",
            409,
            {**facts, "observed_at_ms": now_ms},
        )
    if not row["active"]:
        revoked = row["revoked_ms"]
        when = {"since_ms": revoked} if revoked is not None else {"observed_at_ms": now_ms}
        raise HubError(
            "external_agent_revoked",
            "The agents-v1 installation credential was revoked; the message was not sent",
            409,
            {**facts, **when},
        )
    return row["installation_id"]


def _origin(db, target):
    return db.execute(
        "SELECT o.user_message_id,o.admitted_ms,m.id AS ui_message_id FROM external_turn_origins o"
        " LEFT JOIN messages m ON m.session_id=o.conversation_id AND m.ui_turn=o.user_message_id"
        " WHERE o.conversation_id=? AND o.turn_id=?",
        target,
    ).fetchone()


def _assigned(db, agent_id, conversation, turn):
    row = db.execute(
        "SELECT t.*,s.device_id FROM external_turns t JOIN sessions s ON s.id=t.conversation_id"
        " JOIN devices d ON d.id=s.device_id"
        " WHERE t.conversation_id=? AND t.turn_id=? AND t.agent_id=?"
        " AND s.agent_id=t.agent_id AND d.revoked=0",
        (conversation, turn, agent_id),
    ).fetchone()
    if row is None:
        raise HubError(
            "conversation_unassigned", "This turn is outside the installation's assignment", 404
        )
    return row


def _message_published() -> HubError:
    return HubError("message_already_published", "This turn already has its final message", 409)


def _open(row, *, allow_cancelled=False):
    if row["cancelled_ms"] is not None and not allow_cancelled:
        raise HubError("turn_cancelled", "The person stopped this turn", 409)
    if row["closed_ms"] is not None:
        raise HubError(
            "turn_closed", "This turn has already closed", 409, {"state": row["outcome"]}
        )


def _substituted(row):
    return HubError(
        "attempt_substituted",
        "This request does not own the current attempt",
        409,
        {"claimed": row["claim_generation"] is not None},
    )
