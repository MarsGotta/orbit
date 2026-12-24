import { useCopy } from "../../i18n/CopyProvider";
import { getCopy } from "../../i18n";
import type { AppCommand } from "../../bridge/generated";
import type { FolderCause } from "../../bridge/generated/FolderCause";
import type { FolderLevel } from "../../bridge/generated/FolderLevel";
import type { FolderView } from "../../bridge/generated/FolderView";
import type { LevelState } from "../../bridge/generated/LevelState";
import { Segmented } from "../../design/Segmented";
import styles from "./SettingsView.module.css";

/** Why a folder's bookmark does not open it, in words. */
export function causeText(cause: FolderCause): string {
  switch (cause.kind) {
    case "bookmark_unresolvable":
      return getCopy().folders.missing;
    case "not_a_folder":
      return getCopy().folders.notAFolder;
    case "access_denied":
      return getCopy().folders.accessDenied;
    case "path_too_long":
      return getCopy().folders.tooLong(cause.bytes, cause.max_bytes);
    case "bookmark_too_large":
      return getCopy().folders.bookmarkTooLarge(cause.bytes, cause.max_bytes);
  }
}

/** What the row says beside its level: renewing, why it did not change, or
 * why the saved level could not be read. */
export function levelText(state: LevelState): string {
  const copy = getCopy().folders;
  switch (state.state) {
    case "renewing":
      return copy.renewing;
    case "stored_unreadable":
      return `${copy.levelsUnreadable} (${state.cause})`;
    case "refused": {
      const refusal = state.refusal;
      switch (refusal.kind) {
        case "folder_unavailable":
          return `${causeText(refusal.cause)} ${copy.levelRefused.readd}`;
        case "helper_not_running":
          return copy.levelRefused.helperNotRunning;
        case "helper_restarted":
          return copy.levelRefused.helperRestarted;
        case "timeout":
          return copy.levelRefused.timeout(Math.round(refusal.deadline_ms / 1000));
        case "helper_failed":
          return copy.levelRefused.helperFailed(refusal.code);
        case "not_saved":
          return copy.levelRefused.notSaved;
      }
    }
  }
}

/**
 * «Solo leer» or «Leer y cambiar». Lowering is kept at once; raising waits
 * for macOS to renew the folder's permission, and meanwhile says so and takes
 * no other change. A refusal is said in the row, with its cause.
 */
export function FolderLevelChoice({
  folder,
  name,
  send,
}: {
  folder: FolderView;
  name: string;
  send: (command: AppCommand) => void;
}) {
  const copy = useCopy().folders;
  const renewing = folder.level_state?.state === "renewing";
  return (
    <div className={styles.folderLevel} data-busy={renewing || undefined}>
      <Segmented<FolderLevel>
        label={copy.level(name)}
        onChange={(level) => {
          if (renewing || level === folder.level) return;
          send({ command: "assistant_folder_set_level", id: folder.id, level });
        }}
        options={[
          { value: "read", label: copy.levels.read },
          { value: "change", label: copy.levels.change },
        ]}
        value={folder.level}
      />
      <div aria-live="polite" className={styles.meta} data-level-state={folder.level_state?.state}>
        {folder.level_state !== undefined && levelText(folder.level_state)}
      </div>
    </div>
  );
}
