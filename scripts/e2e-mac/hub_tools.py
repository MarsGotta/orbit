"""How check 27 reaches Orbit Pruebas's folders: the test hub's device
bridge, orbit-mcp's configuration for it, and one call of an orbit-mcp tool.

An agent calls Orbit's tools through orbit-mcp (docs/self-hosting.md,
«Hermes and orbit-mcp»); orbit-mcp signs each request with the device
bridge's key and sends it to the hub over loopback, the only plain HTTP it
accepts. So the test hub gets a `[device_bridge]` with a key of its own, made
once by `real_test.py prepare` beside the Hermes token, and listens on
loopback besides the tailnet. Every run writes `~/.orbit-pruebas/orbit-mcp.toml`
for that key, port and Mac.

Check 27 makes the calls itself, without a model choosing them: `call`
starts the tree's own `server/.venv/bin/orbit-mcp` over stdio with that file,
asks one tool once and closes it, the same way from orbit-mcp on that an
agent's call takes (signed route of the hub, then the Mac).
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import socket
import tempfile
from pathlib import Path

# The test hub's own device bridge: an id of its own, never production's.
KEY_ID = "orbit-pruebas-device"
LOOPBACK = "127.0.0.1"
# The orbit-mcp of the tree under test, never one installed elsewhere.
ORBIT_MCP = Path(__file__).resolve().parents[2] / "server" / ".venv" / "bin" / "orbit-mcp"
# How a refusal starts: its code, then the sentence (orbit_mcp/refusals.py, error_result).
REFUSAL_CODE = re.compile(r"([a-z0-9_]{1,64}): ")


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
        "# orbit-mcp of check 27. scripts/e2e-mac writes it on every run.\n"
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


def call(config: Path, tool: str, arguments: dict, seconds: float) -> dict:
    """One call of an orbit-mcp tool: `{"error", "code", "text"}` as it
    answered (`code` only for a refusal), or `{"failure": why}` when it gave
    no answer within `seconds`, with what orbit-mcp said last on stderr."""
    with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
        try:
            return asyncio.run(asyncio.wait_for(_call(config, tool, arguments, errlog), seconds))
        except TimeoutError:
            failure = f"no answer within {seconds:g} s"
        except Exception as error:  # noqa: BLE001 - every way it fails is the answer's cause
            failure = _innermost(error)
        errlog.seek(0)
        said = [line.strip() for line in errlog.read().splitlines() if line.strip()]
    return {"failure": failure + (f"; orbit-mcp said: {said[-1][:300]}" if said else "")}


async def _call(config: Path, tool: str, arguments: dict, errlog) -> dict:
    # Imported here: isolated_hub imports this module from the system's python3.
    from mcp import ClientSession, StdioServerParameters, stdio_client

    parameters = StdioServerParameters(
        command=str(ORBIT_MCP), env={"ORBIT_MCP_CONFIG": str(config)}
    )
    async with (
        stdio_client(parameters, errlog=errlog) as (read_stream, write_stream),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        result = await session.call_tool(tool, arguments)
    text = "\n".join(block.text for block in result.content if block.type == "text")
    code = REFUSAL_CODE.match(text) if result.is_error else None
    return {"error": result.is_error, "code": code and code.group(1), "text": text}


def _innermost(error: BaseException) -> str:
    """The cause inside the task groups the MCP client wraps it in."""
    while isinstance(error, BaseExceptionGroup) and len(error.exceptions) == 1:
        error = error.exceptions[0]
    return f"{type(error).__name__}: {error}"
