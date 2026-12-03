"""Installation credentials and their generation, shared by CLI and API."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from uuid import uuid4

from ..errors import HubError
from .protocol import OPAQUE


@dataclass(frozen=True)
class Installation:
    agent_id: str
    installation_id: str
    name: str
    permissions: tuple[str, ...]
    generation: int


def credential(token: str) -> str:
    if OPAQUE.fullmatch(token) is None:
        raise HubError("credential_invalid", "An agents-v1 bearer credential is required", 401)
    return hashlib.sha256(token.encode()).hexdigest()


def authenticate(db, digest: str, permission: str | None = None) -> Installation:
    row = db.execute(
        "SELECT i.*, c.generation AS presented_generation, coalesce(p.name,i.name) AS agent_name"
        " FROM external_credentials c JOIN external_installations i USING (agent_id)"
        " LEFT JOIN agent_profiles p USING (agent_id) WHERE c.digest=?",
        (digest,),
    ).fetchone()
    if row is None:
        raise HubError("credential_invalid", "The agents-v1 credential is invalid", 401)
    if not row["active"] or row["presented_generation"] != row["generation"]:
        raise HubError(
            "credential_revoked",
            "The agents-v1 credential has been revoked",
            401,
            {"generation": row["presented_generation"], "current_generation": row["generation"]},
        )
    permissions = tuple(json.loads(row["permissions"]))
    require(permissions, permission)
    return Installation(
        row["agent_id"], row["installation_id"], row["agent_name"], permissions, row["generation"]
    )


def require(permissions: tuple[str, ...], permission: str | None) -> None:
    if permission is not None and permission not in permissions:
        raise HubError(
            "permission_missing",
            "The installation does not have the requested permission",
            403,
            {"permission": permission},
        )


def add(
    db, agent_id: str, name: str, permissions: tuple[str, ...], *, attached_hermes: bool = False
) -> str:
    db.execute(
        "INSERT INTO external_installations(agent_id,installation_id,name,permissions,"
        "generation,active,attached_hermes) VALUES(?,?,?,?,1,1,?)",
        (agent_id, str(uuid4()), name, json.dumps(permissions), attached_hermes),
    )
    return issue(db, agent_id, 1)


def issue(db, agent_id: str, generation: int) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO external_credentials(digest,agent_id,generation) VALUES(?,?,?)",
        (credential(token), agent_id, generation),
    )
    return token
