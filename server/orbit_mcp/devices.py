"""Which Mac a tool call is about: the hub's listing, the file's names and the default."""

from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass, replace

from orbit_hub.protocol import DeviceSummary

from .config import Config
from .hub import HubClient, HubClientError


@dataclass(frozen=True)
class DeviceSelection:
    requested_name: str
    device_id: str
    device: DeviceSummary | None
    same_name: tuple[DeviceSummary, ...] = ()
    notice: str | None = None
    # Every device the hub listed when this one was chosen, so a refusal can
    # name the ones connected now; empty when the hub could not list them.
    inventory: tuple[DeviceSummary, ...] = ()

    @property
    def name(self) -> str:
        return self.device.name if self.device is not None else self.requested_name

    def origin(self) -> str:
        """The line a result from the device ends with, so the agent's own
        history says which Mac a screen, a file or an action came from."""
        subject = "the Mac" if self.device is None or self.device.kind == "mac" else "the device"
        return f"From {subject} «{self.name}»."


class UnknownDevice(HubClientError):
    def __init__(self, devices: list[DeviceSummary], default_device_id: str | None):
        super().__init__("unknown_device")
        self.devices = tuple(devices)
        self.default_device_id = default_device_id


def seen_ago(timestamp: float) -> str:
    seconds = max(0, time.time() - timestamp)
    if seconds < 60:
        return "less than a minute ago"
    return f"{int(seconds // 60)} min ago"


def folded_name(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def validated_devices(rows: list[dict]) -> list[DeviceSummary]:
    try:
        return [DeviceSummary.model_validate(row) for row in rows]
    except (ValueError, TypeError):
        raise HubClientError("invalid_response") from None


def hub_selection(devices: list[DeviceSummary], selected: str) -> DeviceSelection:
    normalized = folded_name(selected)
    exact = [device for device in devices if folded_name(device.name) == normalized]
    if exact:
        matches = exact
    else:
        matching_names = {
            folded_name(device.name)
            for device in devices
            if folded_name(device.name).startswith(normalized)
        }
        if len(matching_names) != 1:
            raise HubClientError("unknown_device")
        matches = [device for device in devices if folded_name(device.name) in matching_names]
    connected = [device for device in matches if device.connected]
    candidates = connected or matches
    chosen = max(candidates, key=lambda device: (device.paired_at, device.last_seen, device.id))
    notice = None
    if len(matches) > 1:
        choice = (
            "the most recently connected identity"
            if connected
            else "the most recently available identity"
        )
        notice = f"Several identities have the name «{chosen.name}»; selected {choice}."
    return DeviceSelection(selected, chosen.id, chosen, tuple(matches), notice)


def identity_selection(devices: list[DeviceSummary], device_id: str) -> DeviceSelection:
    """The device with this id, as the hub lists it."""
    device = next((candidate for candidate in devices if candidate.id == device_id), None)
    name = device.name if device is not None else device_id
    return DeviceSelection(name, device_id, device, inventory=tuple(devices))


async def device_selection(
    config: Config, hub_client: HubClient, name: str | None, device_id: str | None = None
) -> DeviceSelection:
    """The device a call is about: the identity `device_id` when given; else
    the one `name` names; else the Mac of the turn when the hub said which
    (`Config.turn_device`); else one chosen as below, for a translator that
    serves every Mac (Hermes's)."""
    if device_id is not None:
        return identity_selection(validated_devices(await hub_client.devices()), device_id)
    if name is None and config.turn_device is not None:
        rows = await hub_client.devices(fresh=True)
        return identity_selection(validated_devices(rows), config.turn_device)
    selected = name or config.default_device
    try:
        rows = await hub_client.devices(fresh=True) if name is None else await hub_client.devices()
        devices = validated_devices(rows)
    except HubClientError:
        if selected not in config.devices:
            raise
        return DeviceSelection(
            selected,
            config.devices[selected],
            None,
            notice=(
                f"Selected «{selected}» from the file; the hub could not report the Macs."
                if name is None
                else None
            ),
        )
    if name is None and (automatic := _automatic(devices)) is not None:
        return replace(automatic, inventory=tuple(devices))
    selection = _configured_or_named(config, devices, selected)
    if name is None:
        chosen = selection.device.name if selection.device is not None else selected
        notice = f"Selected «{chosen}»: it is the default Mac in the file."
        if selection.notice:
            notice += " " + selection.notice
        selection = replace(selection, notice=notice)
    return replace(selection, inventory=tuple(devices))


def _automatic(devices: list[DeviceSummary]) -> DeviceSelection | None:
    """For a translator that does not know the turn's Mac: the one Mac with a
    turn in progress, or else the only connected one."""
    connected = [device for device in devices if device.connected]
    active = [device for device in connected if device.assistant_turn_active is True]
    if len(active) == 1:
        device = active[0]
        return DeviceSelection(
            device.name,
            device.id,
            device,
            notice=f"Selected «{device.name}»: it has an assistant turn in progress.",
        )
    if len(connected) == 1:
        device = connected[0]
        return DeviceSelection(
            device.name,
            device.id,
            device,
            notice=f"Selected «{device.name}»: it is the only connected Mac.",
        )
    return None


def _configured_or_named(
    config: Config, devices: list[DeviceSummary], selected: str
) -> DeviceSelection:
    """The device the file's alias, the hub's id or the device's name means."""
    if selected in config.devices:
        device_id = config.devices[selected]
        device = next((candidate for candidate in devices if candidate.id == device_id), None)
        reference_name = device.name if device is not None else selected
        same_name = tuple(
            candidate
            for candidate in devices
            if folded_name(candidate.name) == folded_name(reference_name)
        )
        return DeviceSelection(selected, device_id, device, same_name)
    if any(candidate.id == selected for candidate in devices):
        return identity_selection(devices, selected)
    try:
        return hub_selection(devices, selected)
    except HubClientError as exc:
        if exc.code != "unknown_device":
            raise
        default_id = config.devices.get(config.default_device)
        if default_id is None:
            try:
                default_id = hub_selection(devices, config.default_device).device_id
            except HubClientError:
                pass
        raise UnknownDevice(devices, default_id) from None
