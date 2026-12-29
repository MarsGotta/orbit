"""Which paired device a name means: the one rule for the hub and orbit-mcp.

The hub uses it to say on which Mac a tool ran (`runtime.macs`), and the
translator to choose the one a call is about (`orbit_mcp.devices`), which adds
its own notice and refusal. orbit-mcp runs as a process of its own for each
assistant: this module imports only what the translator already loads.
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from .protocol import DeviceSummary


@dataclass(frozen=True)
class NamedDevice:
    device: DeviceSummary
    # Every identity with the name, the chosen one included, as listed: a Mac
    # paired again under its old name is another identity.
    same_name: tuple[DeviceSummary, ...]


def folded_name(value: str) -> str:
    """A name without case or accents, as two names are compared."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def named_device(devices: Sequence[DeviceSummary], name: str) -> NamedDevice | None:
    """The device called `name`, or the only name that starts with it; None
    when no name does, or several. Of the identities that share the name, a
    connected one goes first, then the one paired last."""
    wanted = folded_name(name)
    matches = [device for device in devices if folded_name(device.name) == wanted]
    if not matches:
        beginning = [device for device in devices if folded_name(device.name).startswith(wanted)]
        if len({folded_name(device.name) for device in beginning}) != 1:
            return None
        matches = beginning
    candidates = [device for device in matches if device.connected] or matches
    chosen = max(candidates, key=lambda device: (device.paired_at, device.last_seen, device.id))
    return NamedDevice(chosen, tuple(matches))
