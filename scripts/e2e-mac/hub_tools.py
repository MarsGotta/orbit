"""How the test Hermes reaches Orbit Pruebas's folders: the test hub's device
bridge and orbit-mcp's configuration for it (check 27).

Hermes calls Orbit's tools through orbit-mcp, which it launches from its own
profile (docs/self-hosting.md, «Hermes and orbit-mcp»); orbit-mcp signs each
request with the device bridge's key and sends it to the hub over loopback,
the only plain HTTP it accepts. So the test hub gets a `[device_bridge]` with a
key of its own, made once by `real_test.py prepare` beside the Hermes token,
and listens on loopback besides the tailnet. Every run writes
`~/.orbit-pruebas/orbit-mcp.toml` for that key, port and Mac; the test
profile names that file once, as CONTRIBUTING.md says, and is never written
by the test.
"""

from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path

# The test hub's own device bridge: an id of its own, never production's.
KEY_ID = "orbit-pruebas-device"
LOOPBACK = "127.0.0.1"


def key_path(base: Path) -> Path:
    return base / "secretos" / "device-bridge.key"


def mcp_config_path(base: Path) -> Path:
    return base / "orbit-mcp.toml"


def new_key() -> bytes:
    """The 32 bytes the hub and orbit-mcp sign with (orbit_hub/secret_file.py)."""
    return secrets.token_bytes(32)


def bridge_section(base: Path) -> str:
    return (
        f'\n[device_bridge]\nkey_id = "{KEY_ID}"\n'
        f"credential_file = {json.dumps(str(key_path(base)))}\n"
    )


def write_mcp_config(base: Path, port: int, device: str) -> Path:
    """orbit-mcp's configuration: the test hub on loopback, its key, its Mac."""
    path = mcp_config_path(base)
    path.write_text(
        "# orbit-mcp of the test Hermes. scripts/e2e-mac writes it on every run.\n"
        f'hub_url = "http://{LOOPBACK}:{port}"\n'
        f"default_device = {json.dumps(device)}\n\n[devices]\n\n"
        f'[device_bridge]\nkey_id = "{KEY_ID}"\nkey_file = {json.dumps(str(key_path(base)))}\n',
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def loopback(host: str, port: int) -> list[socket.socket]:
    """The test hub's socket on loopback for orbit-mcp, unless `host` is loopback already."""
    if host == LOOPBACK:
        return []
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((LOOPBACK, port))
    return [listener]
