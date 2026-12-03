"""Store native card requests and the human decisions still awaiting application."""

import json
from dataclasses import dataclass

from ..assistant.backend import (
    ClarificationReceipt,
    ClarificationRequest,
    PermissionReceipt,
    PermissionRequest,
)
from ..errors import HubError
from ..interactions import QUESTIONS_BYTES
from .mailbox import encode
from .protocol import Approval

# Sixteen cards leave room for multiple questions and corrections, while
# bounding durable requests and decision events attached to a single turn.
REQUESTS_PER_TURN = 16


@dataclass(frozen=True)
class Card:
    kind: str
    request: PermissionRequest | ClarificationRequest


@dataclass(frozen=True)
class Applied:
    sequence: int
    answer: PermissionReceipt | ClarificationReceipt
    remaining: Card | None


def _card(request_id, body) -> Card:
    if body["type"] == "approval.request":
        return Card(
            "approval", PermissionRequest(request_id, body["description"], ("once", "deny"))
        )
    questions = body.get("questions")
    return Card(
        "clarify",
        ClarificationRequest(
            request_id,
            body.get("question") or "",
            None if questions is None else tuple(questions),
            tuple(body.get("choices") or ()) or None,
        ),
    )


class Interactions:
    def __init__(self, store, mailbox):
        self.store, self.mailbox = store, mailbox

    def request(self, db, target, request_id, output) -> Card:
        count = db.execute(
            "SELECT count(*) FROM external_interactions WHERE conversation_id=? AND turn_id=?",
            target,
        ).fetchone()[0]
        if count >= REQUESTS_PER_TURN:
            raise HubError(
                "interaction_request_limit",
                "This turn has used its card requests",
                429,
                {"count": count, "max": REQUESTS_PER_TURN},
            )
        body = output.model_dump(exclude={"grant"}, exclude_none=True)
        if not isinstance(output, Approval) and output.questions is not None:
            # pending_data uses this same JSON encoding to decide what the Mac
            # can display. Reject an oversized form instead of dropping its questions.
            size = len(json.dumps(body["questions"]).encode())
            if size > QUESTIONS_BYTES:
                raise HubError(
                    "interaction_questions_too_large",
                    "The card's questions are too large",
                    413,
                    {"bytes": size, "max_bytes": QUESTIONS_BYTES},
                )
        sealed = self._seal(request_id, body)
        self.store.ensure_capacity(len(sealed) + 256)
        db.execute(
            "INSERT INTO external_interactions(conversation_id,turn_id,request_id,body)"
            " VALUES(?,?,?,?)",
            (*target, request_id, sealed),
        )
        return _card(request_id, body)

    def decide(self, device, session, turn, request_id, kind, value, question_id):
        """Only the device route calls this, after its normal card checks."""
        with self.store.transaction() as db:
            row = db.execute(
                "SELECT i.body,i.decision_seq,t.agent_id FROM external_interactions i"
                " JOIN external_turns t USING (conversation_id,turn_id)"
                " JOIN external_installations a ON a.agent_id=t.agent_id"
                " JOIN sessions s ON s.id=t.conversation_id JOIN devices d ON d.id=s.device_id"
                " WHERE i.conversation_id=? AND i.turn_id=? AND i.request_id=? AND s.device_id=?"
                " AND s.agent_id=t.agent_id AND d.revoked=0 AND a.active=1"
                " AND t.claim_generation=a.generation AND t.closed_ms IS NULL"
                " AND t.cancelled_ms IS NULL AND i.body IS NOT NULL",
                (session, turn, request_id, device),
            ).fetchone()
            if row is None:
                raise _expired()
            body = self._open(request_id, row["body"])
            if row["decision_seq"] is not None:
                raise HubError(
                    "interaction_receipt_pending", "This decision already awaits a receipt", 409
                )
            if kind == "approval":
                event = "approval.responded"
                data = {"choice": value}
            else:
                ids = {question["qid"] for question in body.get("questions", [])}
                if (ids and question_id not in ids) or (not ids and question_id is not None):
                    raise HubError(
                        "interaction_question_unknown",
                        "Name a question still pending on this card",
                        409,
                        {"question_count": len(ids)},
                    )
                event = "clarification.responded"
                data = {"answer": value, "question_id": question_id}
            body["answered_question"] = question_id
            try:
                sequence = self.mailbox.append(
                    db,
                    row["agent_id"],
                    session,
                    turn,
                    event,
                    {"request_id": request_id, **data},
                )
            except UnicodeError:
                raise HubError(
                    "interaction_answer_invalid", "The answer must be valid UTF-8", 422
                ) from None
            self._update(db, (session, turn), request_id, body, sequence)
        return sequence

    def apply(self, db, target, output, receipt) -> Applied:
        row = db.execute(
            "SELECT body,decision_seq FROM external_interactions"
            " WHERE conversation_id=? AND turn_id=? AND request_id=? AND body IS NOT NULL",
            (*target, output.request_id),
        ).fetchone()
        if row is None:
            raise _expired()
        sequence = row["decision_seq"]
        if sequence is None:
            raise HubError("interaction_decision_missing", "The card has no decision to apply", 409)
        body = self._open(output.request_id, row["body"])
        question_id = body.pop("answered_question")
        if output.question_id != question_id:
            raise HubError(
                "interaction_question_mismatch", "The receipt names a different question", 409
            )
        remaining = []
        if output.applied and "questions" in body:
            body["questions"] = [
                question for question in body["questions"] if question["qid"] != question_id
            ]
            remaining = [question["qid"] for question in body["questions"]]
        answer = (
            PermissionReceipt(output.applied)
            if body["type"] == "approval.request"
            else ClarificationReceipt("ok" if output.applied else "expired", tuple(remaining))
        )
        self._update(db, target, output.request_id, body if remaining else None, None)
        receipt.update(request_id=output.request_id, applied=output.applied, remaining=remaining)
        return Applied(sequence, answer, _card(output.request_id, body) if remaining else None)

    def pending(self, device):
        with self.store.reading() as db:
            return [
                (
                    row["conversation_id"],
                    _card(row["request_id"], self._open(row["request_id"], row["body"])),
                )
                for row in db.execute(
                    "SELECT i.conversation_id,i.request_id,i.body FROM external_interactions i"
                    " JOIN external_turns t USING (conversation_id,turn_id)"
                    " JOIN external_installations a ON a.agent_id=t.agent_id"
                    " JOIN sessions s ON s.id=t.conversation_id JOIN devices d ON d.id=s.device_id"
                    " WHERE s.device_id=? AND s.agent_id=t.agent_id AND d.revoked=0 AND a.active=1"
                    " AND t.claim_generation=a.generation AND t.closed_ms IS NULL"
                    " AND t.cancelled_ms IS NULL AND i.body IS NOT NULL",
                    (device,),
                )
            ]

    def _update(self, db, target, request_id, body, sequence):
        db.execute(
            "UPDATE external_interactions SET body=?,decision_seq=?"
            " WHERE conversation_id=? AND turn_id=? AND request_id=?",
            (None if body is None else self._seal(request_id, body), sequence, *target, request_id),
        )

    def _seal(self, request_id, body):
        return self.store.encrypt(encode(body), f"external-interaction:{request_id}")

    def _open(self, request_id, body):
        return json.loads(self.store.decrypt(body, f"external-interaction:{request_id}"))


def _expired():
    return HubError("interaction_expired", "This card is no longer pending in the turn", 409)
