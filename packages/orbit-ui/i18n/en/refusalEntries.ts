import { appOperationText } from "./errors";
import { refusalResource } from "./refusalResources";
import { formatQuantity } from "../locale";
import { interrupted, calendarLimit, daemonReply } from "./readRefusals";
import { numberFormat } from "../locale";
import { busyEntry } from "./busy";
import type { RecoveryStep } from "../../bridge/generated/RecoveryStep";
import { helperRefused, helperReplyInvalid } from "./refusalDetails";
import { attachmentRefusalText } from "./attachments";
import { macPermission } from "./permissions";
import type { Refusal, RefusalCode } from "../../bridge/refusal";
import { openSettings, rearm, systemPrivacy, NoticeAction } from "./notices/types";

/**
 * A refused order as the person sees it, including an intentional stop.
 * The interceptor reads this as it reads the notice catalogue.
 * The words say what to do; the refusal's numbers stay in the log.
 */
export type RefusalEntry =
  | { class: "failed"; text?: (refusal: Refusal) => string | undefined }
  | {
      class: "fixable" | "working" | "done";
      text: (refusal: Refusal) => string;
      action?: (refusal: Refusal) => NoticeAction;
    };

const failed = { class: "failed" } as const;

function privacyPane(refusal: Refusal): NoticeAction {
  const permission =
    typeof refusal.permission === "string" ? macPermission(refusal.permission) : undefined;
  return permission && "pane" in permission ? systemPrivacy(permission.pane) : openSettings;
}

const permission = {
  class: "fixable",
  text: (refusal: Refusal) => {
    const name =
      typeof refusal.permission === "string" ? macPermission(refusal.permission)?.name : undefined;
    return name
      ? `${name} permission is missing. Grant it in System Settings.`
      : "A macOS permission is missing. Grant it in System Settings.";
  },
  action: privacyPane,
} as const;

const recoverySteps: Record<RecoveryStep, string> = {
  chunks: "fragments",
  upload_jobs: "pending uploads",
  snapshot: "snapshot",
  environment: "service preparation",
  operations: "pending operations",
  call_preference: "call detection preference",
};

export const refusalEntries: Record<RefusalCode, RefusalEntry> = {
  attachment: { class: "fixable", text: attachmentRefusalText },
  encode_failed: {
    class: "failed",
    text: () => "Orbit couldn’t encode the response to that read.",
  },
  helper_reply_invalid: {
    class: "failed",
    text: helperReplyInvalid,
  },
  read_interrupted: { class: "fixable", text: interrupted },
  helper_refused: {
    class: "fixable",
    text: helperRefused,
  },
  internal: { class: "failed", text: appOperationText },
  protocol_version: {
    class: "fixable",
    text: (r) =>
      `Received protocol version ${formatQuantity(r.received)}; version ${formatQuantity(r.required)} is required.`,
  },
  hub_reply_invalid: {
    class: "failed",
    text: (r) =>
      r.field === "sha256"
        ? `The audio the hub sent isn’t that voice note’s: it doesn’t match its sha256${typeof r.received_bytes === "number" ? ` (${numberFormat().format(r.received_bytes)} bytes received)` : ""}.`
        : `The hub response doesn’t match the contract: field ${String(r.field)}${typeof r.received_bytes === "number" ? `, ${numberFormat().format(r.received_bytes)} bytes received` : ""}.`,
  },
  daemon_reply_invalid: { class: "failed", text: daemonReply },
  calendar_read_limit: { class: "fixable", text: calendarLimit },

  busy: busyEntry,
  calendar_backend_unavailable: failed,
  device_reply_invalid: failed,
  device_reply_timeout: failed,
  engine_unavailable: failed,
  expired: failed,
  helper_not_running: {
    class: "fixable",
    text: () => "Orbit.app isn’t running. Open it to continue.",
  },
  hub_session_invalid_row: failed,
  hub_sessions_cursor_mismatch: failed,
  hub_sessions_unpaged: failed,
  hub_unreachable: {
    class: "fixable",
    text: () => "No connection to the hub. Check the network. Orbit reconnects automatically.",
  },
  invalid_parameter: failed,
  legacy: failed,
  mac_disconnected: failed,
  // «Reintentar transcripción» on a note whose audio this Mac no longer has,
  // and «Reproducir» on a note whose audio neither this Mac nor the hub has.
  not_found: {
    class: "failed",
    text: (refusal) =>
      refusal.resource === "audio"
        ? "That voice note’s audio is no longer on this Mac. Transcription can’t be retried. Record it again."
        : refusal.resource === "voice_note"
          ? "Neither this Mac nor the hub has that voice note’s audio."
          : undefined,
  },
  not_paired: {
    class: "fixable",
    text: () => "This Mac isn’t paired with the hub. Pair it in Settings.",
    action: () => openSettings,
  },
  outcome_unknown: failed,
  pending_recording: failed,
  physical_work_finishing: failed,
  permission_denied: permission,
  permission_not_granted: permission,
  permission_unknown: {
    class: "working",
    text: (refusal) => {
      const name =
        typeof refusal.permission === "string"
          ? macPermission(refusal.permission)?.name
          : undefined;
      return `Orbit doesn’t yet know whether macOS grants ${name ?? "that permission"}. Wait for the Mac to report it; this isn’t a denial.`;
    },
  },
  privacy_stopped: {
    class: "done",
    text: () => "Everything is stopped. Rearm Orbit to continue.",
    action: () => rearm,
  },
  recovering: {
    class: "working",
    text: (refusal) => {
      const step =
        typeof refusal.step === "string" ? recoverySteps[refusal.step as RecoveryStep] : undefined;
      return `Orbit is recovering its store: step ${step ?? "unknown"}, ${formatQuantity(refusal.elapsed_ms)} ms elapsed. Wait until it finishes.`;
    },
  },
  revision_changed: failed,
  storage_failed: failed,
  timeout: failed,
  too_large: {
    class: "failed",
    text: (r) =>
      `Resource ${refusalResource(r.resource)} is ${formatQuantity(r.bytes)} bytes; the maximum is ${formatQuantity(r.max_bytes)}.`,
  },
  too_many: {
    class: "failed",
    text: (r) =>
      `There are ${formatQuantity(r.count)} items of ${refusalResource(r.resource)}; the maximum is ${formatQuantity(r.max)}.`,
  },
  update: failed,
  upstream_failed: failed,
  work_expired: failed,
  work_in_flight: failed,
  // The assistant's folders: these reach Deimos with their paths; in the app
  // only the missing folder has something to fix.
  no_folders: {
    class: "fixable",
    text: () => "The assistant has no folders from this Mac. Add them in Settings.",
    action: () => openSettings,
  },
  outside_folders: failed,
  folder_unavailable: {
    class: "fixable",
    text: (refusal) =>
      `Folder ${String(refusal.path)} can no longer be opened. Remove it and add it again in Settings.`,
    action: () => openSettings,
  },
  file_unavailable: failed,
  file_too_large: failed,
  // A change the assistant asked for in a folder; said to it, with its path.
  folder_read_only: failed,
  folder_root: failed,
  file_change_unknown: failed,
  // A device that does not handle an order's group; no screen of the app
  // asks such a device yet, and the bridge's notice is silent.
  device_capability_missing: failed,
  // A plugin call or its answer over its size, refused by this Mac.
  plugin_call_too_large: {
    class: "failed",
    text: (r) =>
      `The request to the plugin is ${formatQuantity(r.bytes)} bytes; the maximum is ${formatQuantity(r.max_bytes)}.`,
  },
  plugin_response_too_large: {
    class: "failed",
    text: (r) =>
      `The plugin’s answer is ${formatQuantity(r.bytes)} bytes; the maximum is ${formatQuantity(r.max_bytes)}.`,
  },
};
