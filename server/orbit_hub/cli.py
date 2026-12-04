"""Local administrator commands. Starting the service is always explicit."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .backup import BackupError, nightly, restore_copy
from .protocol import HubError
from .urls import LOOPBACK_HOSTS

if TYPE_CHECKING:
    from .config import Settings


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Orbit device hub")
    parser.add_argument("--config", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create the key and the encrypted store (once)")
    pair = commands.add_parser("pair-code", help="Create a one-time pairing code")
    pair.add_argument("--ttl", type=int, default=300)
    revoke = commands.add_parser("revoke", help="Revoke a device")
    revoke.add_argument("device_id")
    commands.add_parser("devices", help="List device identities and revocation")
    from .external_agents.admin import commands as agent_commands

    agent_commands(commands.add_parser("agents", help="Manage external agent credentials"))
    backup = commands.add_parser(
        "backup", help="Copy the database into a directory, keeping 7 daily and 4 weekly copies"
    )
    backup.add_argument("destination", type=Path)
    restore = commands.add_parser(
        "restore", help="Put a copy into an empty data directory and check it with the key"
    )
    restore.add_argument("copy", type=Path)
    serve = commands.add_parser("serve", help="Serve HTTP and WebSocket")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8788)
    serve.add_argument("--tls-cert", type=Path)
    serve.add_argument("--tls-key", type=Path)
    return parser


def main() -> None:
    try:
        args = parser().parse_args()
        # Imported here: both read the plugin registry, and a manifest the hub
        # does not take is refused below in one line, as any other cause.
        from .config import Settings
        from .storage import Store, initialize

        settings = Settings.load(args.config)
        if args.command == "init":
            initialize(settings.data_dir, settings.key_file)
            Store(settings.data_dir, settings.key_file).close()
            print("Encrypted store initialized. Keep a safe copy of the key.")
        elif args.command == "backup":
            # The key stays out of the copy (docs/self-hosting.md, "Backups").
            today = datetime.now(UTC).astimezone().date()  # the server's own day
            for line in nightly(settings.data_dir, args.destination, today):
                print(line)
        elif args.command == "restore":
            restore(settings, args.copy)
        elif args.command == "serve":
            serve(settings, args)
        else:
            administer(settings, args)
    except (OSError, ValueError, HubError, BackupError, sqlite3.Error) as exc:
        print(f"Orbit Hub: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


def restore(settings: Settings, copy: Path) -> None:
    from .storage import Store

    size = restore_copy(copy, settings.data_dir)
    try:
        Store(settings.data_dir, settings.key_file).close()
    except BaseException:
        # The data directory was empty: leave it so.
        for suffix in ("", "-wal", "-shm"):
            (settings.data_dir / f"hub.sqlite3{suffix}").unlink(missing_ok=True)
        raise
    print(
        f"Restored {copy} ({size} bytes) into {settings.data_dir}; "
        "it opens with the configured key."
    )


def serve(settings: Settings, args) -> None:
    loopback = settings.allow_insecure_localhost and args.host in LOOPBACK_HOSTS
    if not args.tls_cert and not loopback:
        raise ValueError(
            "serve requires TLS unless allow_insecure_localhost is set and the host is loopback"
        )
    if bool(args.tls_cert) != bool(args.tls_key):
        raise ValueError("TLS requires both --tls-cert and --tls-key")
    from dataclasses import replace

    import uvicorn
    from uvicorn.config import STARTUP_FAILURE

    from .app import create_app
    from .assistant.local_mcp import listener_url, prepare

    settings = replace(settings, tls_key_file=args.tls_key)
    settings = prepare(settings, listener_url(settings, args))
    app = create_app(settings)

    class HubServer(uvicorn.Server):
        async def shutdown(self, sockets=None):
            # ASGI lifespan shutdown runs only after Uvicorn drains requests.
            app.state.external_agent_routes.stop_waiting()
            await super().shutdown(sockets)

    server = HubServer(
        uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            ssl_certfile=str(args.tls_cert) if args.tls_cert else None,
            ssl_keyfile=str(args.tls_key) if args.tls_key else None,
            ws_max_size=settings.max_frame_bytes,
            ws_max_queue=16,
            limit_concurrency=64,
            access_log=False,
            proxy_headers=False,
        )
    )
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        raise SystemExit(STARTUP_FAILURE)


def administer(settings: Settings, args) -> None:
    """The commands on the devices: a pairing code, a revocation, the list."""
    from .storage import Store

    store = Store(settings.data_dir, settings.key_file)
    try:
        if args.command == "agents":
            from .external_agents.admin import administer as manage_agents

            manage_agents(store, settings, args)
        elif args.command == "pair-code":
            print(store.devices.create_code(time.time(), args.ttl))
        elif args.command == "revoke":
            store.devices.revoke(args.device_id)
            print(
                "Credential revoked. The hub will request interruption and close its "
                "connections; this does not undo actions already performed."
            )
        else:
            print(json.dumps(store.devices.all(), indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
