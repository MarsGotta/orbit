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
    from .tool_access import TOOL_PERMISSIONS

    add.add_argument("--permission", choices=(*PERMISSIONS, *TOOL_PERMISSIONS), action="append")
    for action in ("rotate", "revoke"):
        actions.add_parser(action).add_argument("id")


def administer(store, settings, args):
    if args.agent_command == "add-external":
        permissions = tuple(dict.fromkeys(args.permission or DEFAULT_PERMISSIONS))
        print(register(store, settings, args.id, args.name, permissions))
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
    if agent_id == IMPLICIT_AGENT_ID:
        raise HubError(
            "agent_id_taken", "The id default is reserved for the hub's default agent", 409
        )
    if (why := name_refusal(name)) is not None:
        raise ValueError(f"name {why}")
    configured, _ = settings.agent_configurations()
    with store.transaction() as db:
        names = names_in(db, {agent.id: agent.name for agent in configured})
        check_add(db, names, agent_id, name)
        return identity.add(db, agent_id, name, permissions)
