import { useCopy } from "../../i18n/CopyProvider";
import { useEffect, useState } from "react";
import type { AppCommand } from "../../bridge/generated";
import type { AppView as AppSnapshot } from "../../state/app-view";
import { useFeedback } from "../../design/feedback";
import { Field } from "../../design/Field";
import { Segmented } from "../../design/Segmented";
import { Skeleton } from "../../design/Skeleton";
import { chooseTheme, useThemeChoice, type ThemeChoice } from "../../design/theme";

import { Group, List, SectionHeading } from "../../shared/SettingsLayout";
import { LanguageSetting } from "./LanguageSetting";
import type { AgentPort } from "../../shared/agent/agent-port";
import { ConversationPreferences } from "./ConversationPreferences";
import type { SettingsFrameSections } from "./frame-sections";
import styles from "./SettingsView.module.css";

type Send = (command: AppCommand) => unknown;
type Settings = AppSnapshot["settings"];

/** «Tu nombre», saved when the person leaves the field (or presses ↵). */
function NameField({ send, settings }: { send: Send; settings: Settings }) {
  const base = useCopy();
  const known = settings.profile?.name ?? "";
  const [name, setName] = useState(known);
  const { feedback, track } = useFeedback();
  useEffect(() => setName(known), [known]);
  if (settings.profile === undefined)
    return (
      <div aria-busy="true" className={styles.padded}>
        <Skeleton widths={["20%", "70%"]} />
      </div>
    );
  return (
    <div className={styles.padded}>
      <Field
        help={base.settings.yourNameHelp}
        label={base.settings.yourName}
        onBlur={() => {
          const next = name.trim() || null;
          if (next === (settings.profile?.name ?? null)) return;
          // A refused order (`false`) is not «✓ Guardado»: its notice says why.
          const sent = Promise.resolve(send({ command: "profile_set", name: next }));
          track(
            sent.then((taken) => (taken === false ? Promise.reject(new Error("refused")) : taken)),
          );
        }}
        onChange={(event) => setName(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
        }}
        placeholder={base.settings.yourNamePlaceholder}
        saved={feedback === "done"}
        value={name}
      />
    </div>
  );
}

/** System follows macOS; Light and Dark fix the theme on this Mac. */
function Appearance() {
  const base = useCopy();
  const theme = useThemeChoice();
  return (
    <Segmented<ThemeChoice>
      label={base.settings.theme}
      onChange={chooseTheme}
      options={[
        { value: "system", label: base.settings.system },
        { value: "light", label: base.settings.light },
        { value: "dark", label: base.settings.dark },
      ]}
      value={theme}
    />
  );
}

/** Settings › General: the account, this Mac, the look, the start and the updates. */
export function GeneralSection({
  agent,
  frame,
  onReopenOnboarding,
  send,
  snapshot,
}: {
  agent?: AgentPort;
  frame?: SettingsFrameSections;
  onReopenOnboarding: (mode?: "pair") => void;
  send: Send;
  snapshot: AppSnapshot;
}) {
  const base = useCopy();
  const settings = snapshot.settings;
  const availability = snapshot.status_availability?.state;
  const statusKnown = availability !== "unknown" && availability !== "absent";
  const frameGroups = frame && (
    <>
      <Group label={base.settings.startup}>
        <List>{frame.loginItem({ send, settings })}</List>
      </Group>
      <Group label={base.settings.updates}>{frame.updates({ send, settings })}</Group>
    </>
  );
  return (
    <>
      <SectionHeading
        lead={base.settings.leads.general}
        title={base.shell.settingsSections.general}
      />
      <Group label={base.settings.account}>
        <List>
          <NameField send={send} settings={settings} />
          {frame?.thisDevice({ onReopen: onReopenOnboarding, settings, statusKnown })}
          <div className={styles.padded}>
            <button className={styles.link} onClick={() => onReopenOnboarding()} type="button">
              {base.settings.reopenOnboarding}
            </button>
          </div>
        </List>
      </Group>
      <LanguageSetting send={send} />
      {agent && settings.hub.paired && (
        <ConversationPreferences
          key={settings.hub.device_id_short ?? settings.hub.url ?? undefined}
          agent={agent}
        />
      )}
      <Group label={base.settings.appearance}>
        <Appearance />
      </Group>
      {frameGroups}
    </>
  );
}
