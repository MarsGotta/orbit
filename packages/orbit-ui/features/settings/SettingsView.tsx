import { settingsSectionKey } from "../../state/ui";
import { useCopy } from "../../i18n/CopyProvider";
import { useState } from "react";
import type { AppCommand } from "../../bridge/generated";
import type { AppView as AppSnapshot } from "../../state/app-view";
import { ViewError } from "../../design/ViewError";

import { SETTINGS_SECTIONS, type SettingsSection } from "../../state/ui";
import type { AgentPort } from "../../shared/agent/agent-port";
import { AssistantSection } from "./AssistantSection";
import { GeneralSection } from "./GeneralSection";
import { SectionHeading } from "../../shared/SettingsLayout";
import type { SettingsFrameSections } from "./frame-sections";
import { MeetingDictionaries } from "./MeetingDictionaries";
import { PrivacySection } from "./PrivacySection";
import { AISettings } from "./AISettings";
import { RecordingSection } from "./RecordingSection";
import { NoteTemplates } from "./templates/NoteTemplates";
import { VaultSettingsView } from "./VaultSettingsView";
import type { VaultPort } from "../../shared/vault/vault-request";
import styles from "./SettingsView.module.css";

export interface SettingsViewProps {
  /** The assistants' call to the hub (the primary); absent where it cannot be made. */
  agent?: AgentPort;
  vault?: VaultPort;
  /** What only this device's frame shows; without it, those pieces do not appear. */
  frame?: SettingsFrameSections;
  error: string | null;
  onReopenOnboarding: (mode?: "pair") => void;
  send: (command: AppCommand) => unknown;
  snapshot: AppSnapshot;
  /** The section the route names (`#/settings/{id}`); `general` without one. */
  section?: SettingsSection;
  /** Opens another section; the router changes the route. Without it the view keeps its own. */
  onSection?: (section: SettingsSection) => void;
}

function Section({
  agent,
  vault,
  frame,
  error,
  onReopenOnboarding,
  send,
  snapshot,
  section,
}: SettingsViewProps & { section: SettingsSection }) {
  const es = useCopy();
  switch (section) {
    case "general":
      return (
        <GeneralSection
          agent={agent}
          frame={frame}
          onReopenOnboarding={onReopenOnboarding}
          send={send}
          snapshot={snapshot}
        />
      );
    case "privacidad":
      return <PrivacySection frame={frame} send={send} snapshot={snapshot} />;
    case "grabacion":
      return <RecordingSection send={send} snapshot={snapshot} />;
    case "asistentes":
      return <AssistantSection agent={agent} send={send} snapshot={snapshot} />;
    case "reuniones":
      return (
        <>
          <SectionHeading
            lead={es.settings.leads.meetings}
            title={es.shell.settingsSections.meetings}
          />
          <NoteTemplates
            daemon={snapshot.connection.daemon}
            error={error}
            library={snapshot.notes?.library}
            send={send}
          />
          <MeetingDictionaries library={snapshot.notes?.library} send={send} />
        </>
      );
    case "ia":
      return <AISettings agent={agent} snapshot={snapshot} />;
    case "notas":
      return <VaultSettingsView port={vault} />;
  }
}

/**
 * Settings: five sections with their index at the left and «Salir de Orbit»
 * with the version under it. The window's top bar names the one open
 * («Ajustes / Privacidad y permisos»), as the route does.
 */
export default function SettingsView(props: SettingsViewProps) {
  const es = useCopy();
  const [own, setOwn] = useState<SettingsSection>(props.section ?? "general");
  const current = props.section ?? own;
  const open = props.onSection ?? setOwn;
  const missing = props.frame?.missingPermissions(props.snapshot.settings) ?? 0;
  return (
    <div className={styles.page}>
      <div className={styles.index}>
        <h1 className={styles.indexTitle}>{es.settings.title}</h1>
        <nav aria-label={es.settings.index} className={styles.indexList}>
          {SETTINGS_SECTIONS.map((id) => (
            <button
              aria-current={id === current ? "page" : undefined}
              className={styles.indexItem}
              key={id}
              onClick={() => open(id)}
              type="button"
            >
              <span className={styles.indexLabel}>
                {es.shell.settingsSections[settingsSectionKey(id)]}
              </span>
              {id === "privacidad" && missing > 0 && (
                <span className={styles.indexBadge}>
                  <span aria-hidden="true" className={styles.dot} />
                  {es.settings.missing(missing)}
                </span>
              )}
            </button>
          ))}
        </nav>
        <div className={styles.indexEnd}>
          <button
            className={styles.exit}
            onClick={() => void props.send({ command: "quit" })}
            type="button"
          >
            {es.settings.exit}
          </button>
          <span className={styles.version}>
            {es.settings.appVersion(props.snapshot.settings.versions.app)}
          </span>
        </div>
      </div>
      <div className={styles.main}>
        <div className={styles.scroll}>
          <div className={styles.content} key={current}>
            <ViewError error={props.error} />
            <Section {...props} section={current} />
          </div>
        </div>
      </div>
    </div>
  );
}
