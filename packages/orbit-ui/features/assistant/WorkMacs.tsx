import { KiIcon } from "@kimen/react/ki-icon";
import "@kimen/elements/icons/unplug";
import "@kimen/tokens/css/ki-icon";
import type { ChatSnapshot } from "../../bridge/generated/ChatSnapshot";
import type { DeviceLink } from "../../bridge/generated/DeviceLink";
import type { DeviceRef } from "../../bridge/generated/DeviceRef";
import { useCopy } from "../../i18n/CopyProvider";
import { useNow } from "../../use-now";
import styles from "./AssistantView.module.css";

/** What the chat knows of the hub's Macs: this one, and each one's link as the hub's last `devices` said. */
export type Macs = Pick<ChatSnapshot, "device_id" | "devices">;

/**
 * A Mac's link: connected, known disconnected, or unknown. Unknown is a Mac
 * the hub's last `devices` did not list, or none arrived (an older hub, a
 * lost link): never «not connected».
 */
export function macLink(macs: Macs | undefined, id: string): DeviceLink | "unknown" {
  return macs?.devices?.[id] ?? "unknown";
}

/** The Mac a step used, when it is not this one; a step on this Mac names none. */
export function otherMac(macs: Macs | undefined, device: DeviceRef | undefined): DeviceRef | null {
  return device === undefined || device.id === macs?.device_id ? null : device;
}

/** The Macs a turn used that are not this one and are known to be disconnected. */
export function offlineMacs(macs: Macs | undefined, devices: DeviceRef[]): DeviceRef[] {
  return devices.filter((device) => {
    const link = macLink(macs, device.id);
    return otherMac(macs, device) !== null && link !== "unknown" && link.state === "disconnected";
  });
}

/** The mark of a Mac known to be disconnected, with since when on hover when the hub said. */
export function MacOffline({ device, macs }: { device: DeviceRef; macs: Macs | undefined }) {
  const copy = useCopy().assistant.work;
  const now = useNow(null);
  const link = macLink(macs, device.id);
  if (link === "unknown" || link.state !== "disconnected") return null;
  const help = copy.macOffline(device.name, link.last_seen_ms ?? null, now);
  return (
    <span aria-label={help} className={styles.macOffline} role="img" title={help}>
      <KiIcon className={styles.macOfflineIcon} name="unplug" />
    </span>
  );
}
