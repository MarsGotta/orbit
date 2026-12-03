"""Tool grants and action receipts share the mailbox's assigned attempt."""

from uuid import UUID

from pydantic import Field

from ..assistant.access import GROUPS, TOOL_GROUP
from ..errors import HubError, PrivateError
from ..identifiers import RecordingId
from .identity import require
from .protocol import OPAQUE, Strict

# These tools have resource checks but no Orbit group switch.
UNGROUPED_SCOPES = {
    "orbit_devices": "devices",
    "orbit_attachment": "attachments",
    "orbit_skill": "skills",
}
TOOL_PERMISSIONS = tuple(f"tools:{group}" for group in (*GROUPS, *UNGROUPED_SCOPES.values()))


def permission_for(name):
    group = TOOL_GROUP.get(name) or UNGROUPED_SCOPES.get(name)
    return f"tools:{group}" if group is not None else None


class ToolCall(Strict):
    conversation_id: RecordingId
    turn_id: RecordingId
    grant: str = Field(pattern=f"^{OPAQUE.pattern}$", repr=False)
    arguments: dict


class ToolAttempt:
    def __init__(self, hub, digest: str, name: str, call: ToolCall):
        self.hub, self.digest, self.name, self.call = hub, digest, name, call
        self.store = hub.store

    def check(self, *, receipt_only=False):
        with self.store.read_snapshot() as db:
            return self.authorize(db, receipt_only=receipt_only)

    def authorize(self, db, *, receipt_only=False):
        caller, row = self.store.external_agents.assigned_attempt(
            db,
            self.digest,
            self.call.conversation_id,
            self.call.turn_id,
            self.call.grant,
            receipt_only=receipt_only,
        )
        require(caller.permissions, permission_for(self.name))
        group = TOOL_GROUP.get(self.name)
        if group is not None:
            self.hub.access.require(caller.agent_id, group)
        return caller, row["device_id"]

    def operation_id(self, key: str) -> str:
        # Keep the existing Mac UUID wire type. The keyed ID separates a caller's
        # retry key from other operations even across hub restarts.
        digest = self.store.external_agents.mailbox.sign(
            ["tool-action", self.call.conversation_id, self.call.turn_id, self.call.grant, key]
        )
        return str(UUID(bytes=digest[:16], version=4))

    def action_fingerprint(self, db, operation_id: str) -> str | None:
        row = db.execute(
            "SELECT digest FROM external_receipts WHERE conversation_id=? AND turn_id=? AND key=?",
            (self.call.conversation_id, self.call.turn_id, f"tool:{operation_id}"),
        ).fetchone()
        return row["digest"] if row is not None else None

    def existing_action(self, operation_id: str, payload: dict | None = None) -> None:
        with self.store.read_snapshot() as db:
            self.authorize(db, receipt_only=True)
            fingerprint = self.action_fingerprint(db, operation_id)
        if fingerprint is None:
            raise PrivateError(404, "operation_not_found")
        if payload is not None and fingerprint != self.store.operations.fingerprint(payload):
            raise HubError("idempotency_collision", "The key names a different Mac action", 409)

    def reserve_action(self, device: str, operation_id: str, payload: dict) -> None:
        with self.store.transaction() as db:
            self.authorize(db)
            self.store.operations.reserve(device, operation_id, payload, transaction=db)
            db.execute(
                "INSERT INTO external_receipts(conversation_id,turn_id,key,digest,body)"
                " VALUES(?,?,?,?,'{}')",
                (
                    self.call.conversation_id,
                    self.call.turn_id,
                    f"tool:{operation_id}",
                    self.store.operations.fingerprint(payload),
                ),
            )
