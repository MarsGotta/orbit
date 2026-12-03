"""Local administrator commands for agents-v1."""

import time

from . import identity
from .protocol import DEFAULT_PERMISSIONS, PERMISSIONS


def commands(parser):
    actions = parser.add_subparsers(dest="agent_command", required=True)
    add = actions.add_parser(
        "add-external", help="Register one installation and print its credential"
    )
    add.add_argument("--id", required=True)
    add.add_argument("--name", required=True)
    attach = actions.add_parser(
        "attach-external", help="Register one agents-v1 installation for a configured Hermes agent"
    )
    attach.add_argument("id")
    from .tool_access import TOOL_PERMISSIONS

    for command in (add, attach):
        command.add_argument(
            "--permission", choices=(*PERMISSIONS, *TOOL_PERMISSIONS), action="append"
        )
    for action in ("rotate", "revoke"):
        actions.add_parser(action).add_argument("id")


def administer(store, settings, args):
    if args.agent_command in {"add-external", "attach-external"}:
        permissions = tuple(dict.fromkeys(args.permission or DEFAULT_PERMISSIONS))
        print(register(store, settings, args.id, getattr(args, "name", None), permissions))
    elif args.agent_command == "rotate":
        print(
            store.external_agents.change_credential(
                args.id, rotate=True, now_ms=round(time.time() * 1000)
            )
        )
    else:
        store.external_agents.change_credential(
            args.id, rotate=False, now_ms=round(time.time() * 1000)
        )
        print("External agent credential revoked.")


def register(store, settings, agent_id, name, permissions):
    from ..assistant.agent_kinds import AGENT_ID, IMPLICIT_AGENT_ID, name_refusal
    from ..assistant.roster import check_add, names_in
    from ..errors import HubError

    if AGENT_ID.fullmatch(agent_id) is None:
        raise ValueError(f"id must have 1–32 characters of a-z, 0-9 and -; got {len(agent_id)}")
    configured, _ = settings.agent_configurations()
    if name is None:
        agent = next((agent for agent in configured if agent.id == agent_id), None)
        if agent is None or agent.kind != "hermes":
            raise HubError(
                "hermes_agent_not_configured",
                "An attached installation requires a configured Hermes agent with that id",
                404,
            )
        with store.transaction() as db:
            if db.execute(
                "SELECT 1 FROM external_installations WHERE agent_id=?", (agent_id,)
            ).fetchone():
                raise HubError("agent_id_taken", "This agent already has an installation", 409)
            return identity.add(db, agent_id, agent.name, permissions, attached_hermes=True)
    if agent_id == IMPLICIT_AGENT_ID:
        raise HubError(
            "agent_id_taken", "The id default is reserved for the hub's default agent", 409
        )
    if (why := name_refusal(name)) is not None:
        raise ValueError(f"name {why}")
    with store.transaction() as db:
        names = names_in(db, {agent.id: agent.name for agent in configured})
        check_add(db, names, agent_id, name)
        return identity.add(db, agent_id, name, permissions)
