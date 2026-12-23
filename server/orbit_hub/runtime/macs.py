"""The person's paired Macs as the hub sees them now, and the `devices`
event that tells every connected Mac about them (contracts/hub-v1.md).

A Mac learns from it which of the person's other Macs are connected, so it
can say on which Mac a step ran and why another one cannot answer. Each
connected Mac gets it right after `ready`, and again whenever a Mac connects,
disconnects, pairs or is revoked. The hub has no rename: a Mac that changes
its name pairs again.
"""

from collections.abc import Mapping

from orbit_mcp.devices import hub_selection
from orbit_mcp.hub import HubClientError

from ..protocol import DeviceSummary, emit

# The devices one `devices` event lists. What it protects: the frame every
# connected Mac receives on each change, and what the Mac keeps of it. Each
# entry is an id, a name of at most 80 characters, a flag and a time, under
# 250 bytes: 64 of them stay under 16 KiB, far below the 1 MiB the Mac reads
# in one hub frame (`MAX_HUB_INCOMING_FRAME_BYTES`). Why 64: far more Macs
# than one person pairs, and the figure the hub already uses for one device's
# live turns (`DeviceRuntime.snapshot`). It does not limit how many devices
# may pair, nor which one a tool may name; the event says how many it left
# out (`omitted`). The Mac's copy is registered in contracts/constants.json.
DEVICES_EVENT_LIMIT = 64


def is_connected(runtimes: Mapping, device: str) -> bool:
    """Whether a socket of `device` is open now, as the device bridge reads it."""
    runtime = runtimes.get(device)
    return runtime is not None and not runtime.revoked and bool(runtime.listeners)


def listing(store, runtimes: Mapping) -> list[dict]:
    """Every paired device not revoked, in pairing order, with `connected`."""
    return [
        {**row, "connected": is_connected(runtimes, row["id"])} for row in store.devices.active()
    ]


def devices_event(store, runtimes: Mapping) -> dict:
    rows = listing(store, runtimes)
    data: dict = {
        "devices": [
            {
                "id": row["id"],
                "name": row["name"],
                "connected": row["connected"],
                "last_seen_ms": None
                if row["last_seen"] is None
                else round(row["last_seen"] * 1000),
            }
            for row in rows[:DEVICES_EVENT_LIMIT]
        ]
    }
    if len(rows) > DEVICES_EVENT_LIMIT:
        data["omitted"] = len(rows) - DEVICES_EVENT_LIMIT
    return emit("devices", data)


def announce(store, runtimes: Mapping, *, but: str | None = None) -> None:
    """Every connected Mac, but `but`, gets the devices as they are now."""
    frame = devices_event(store, runtimes)
    for device, runtime in list(runtimes.items()):
        if device != but:
            runtime.offer(frame)


def named_device(store, runtimes: Mapping, name: str) -> dict | None:
    """The device a tool call names, chosen the way orbit-mcp chooses it
    (`orbit_mcp.devices.hub_selection`); None when no device has that name."""
    devices = [DeviceSummary(**row) for row in listing(store, runtimes)]
    try:
        chosen = hub_selection(devices, name).device
    except HubClientError:
        return None
    return None if chosen is None else {"id": chosen.id, "name": chosen.name}
