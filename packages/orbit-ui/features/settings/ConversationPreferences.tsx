import { useId, useState } from "react";
import type { AgentCall } from "../../bridge/generated/AgentCall";
import type { AgentOutcome } from "../../bridge/generated/AgentOutcome";
import type { ConversationPreferenceSettings } from "../../bridge/generated/ConversationPreferenceSettings";
import type { ResponseLanguage } from "../../bridge/generated/ResponseLanguage";
import { textBytes, useAgentSetting } from "../../bridge/use-agent-setting";
import { Button } from "../../design/Button";
import { Field } from "../../design/Field";
import { Select } from "../../design/Select";
import { Skeleton } from "../../design/Skeleton";
import { useCopy } from "../../i18n/CopyProvider";
import type { AgentPort } from "../../shared/agent/agent-port";
import { Group } from "../../shared/SettingsLayout";
import styles from "./SettingsView.module.css";

const LOAD: AgentCall = { call: "conversation_preferences" };
const read = (outcome: AgentOutcome) =>
  outcome.outcome === "conversation_preferences" ? outcome.settings : undefined;

export function ConversationPreferences({ agent }: { agent: AgentPort }) {
  const c = useCopy();
  const view = useAgentSetting(agent, LOAD, read);
  return (
    <Group label={c.settingsInline.conversationPreferences}>
      {view.value === undefined ? (
        <div className={styles.padded}>
          {view.error ? (
            <>
              <p role="alert">{view.error}</p>
              <Button onClick={view.retry}>{c.failure.retry}</Button>
            </>
          ) : (
            <Skeleton widths={["45%", "75%"]} />
          )}
        </div>
      ) : (
        <PreferencesForm initial={view.value} view={view} />
      )}
    </Group>
  );
}

function PreferencesForm({
  initial,
  view,
}: {
  initial: ConversationPreferenceSettings;
  view: ReturnType<typeof useAgentSetting<ConversationPreferenceSettings>>;
}) {
  const c = useCopy();
  const [draft, setDraft] = useState(initial.preferences);
  const [saved, setSaved] = useState(false);
  const current = (view.value ?? initial).preferences;
  const dirty =
    draft.language !== current.language ||
    draft.tone !== current.tone ||
    draft.about_you !== current.about_you;
  const invalid =
    textBytes(draft.tone) > initial.max_tone_bytes ||
    textBytes(draft.about_you) > initial.max_about_you_bytes;
  return (
    <form
      className={styles.conversationPreferences}
      onSubmit={(event) => {
        event.preventDefault();
        if (!dirty || invalid || view.saving) return;
        void view
          .save({ call: "save_conversation_preferences", preferences: draft })
          .then(setSaved);
      }}
    >
      <PreferenceFields
        limits={initial}
        draft={draft}
        disabled={view.saving}
        update={(patch) => {
          setDraft({ ...draft, ...patch });
          setSaved(false);
        }}
      />
      {view.error && <p role="alert">{view.error}</p>}
      <p className={styles.preferenceHelp}>{c.settingsInline.codexPreferencesHelp}</p>
      <div className={styles.preferenceActions}>
        <Button type="submit" disabled={!dirty || invalid || view.saving}>
          {c.controls.save}
        </Button>
        <span aria-live="polite">{saved && c.controls.saved}</span>
      </div>
    </form>
  );
}

function PreferenceFields({
  limits,
  draft,
  disabled,
  update,
}: {
  limits: ConversationPreferenceSettings;
  draft: ConversationPreferenceSettings["preferences"];
  disabled: boolean;
  update: (patch: Partial<ConversationPreferenceSettings["preferences"]>) => void;
}) {
  const c = useCopy();
  const copy = c.settingsInline;
  const aboutId = useId();
  const toneBytes = textBytes(draft.tone);
  const aboutBytes = textBytes(draft.about_you);
  return (
    <>
      <Select
        label={copy.responseLanguage}
        value={draft.language}
        onChange={(value) => update({ language: value as ResponseLanguage })}
        disabled={disabled}
        options={[
          { value: "auto", label: copy.automaticResponseLanguage },
          { value: "en", label: c.settings.english },
          { value: "es", label: c.settings.spanish },
        ]}
      />
      <Field
        disabled={disabled}
        label={copy.conversationTone}
        help={copy.contextBytes(toneBytes, limits.max_tone_bytes)}
        aria-invalid={toneBytes > limits.max_tone_bytes}
        value={draft.tone}
        onChange={(event) => update({ tone: event.target.value })}
      />
      <div className={styles.preferenceField}>
        <label htmlFor={aboutId}>{copy.aboutYou}</label>
        <textarea
          id={aboutId}
          aria-describedby={aboutId + "-limit"}
          className={styles.preferenceText}
          disabled={disabled}
          aria-invalid={aboutBytes > limits.max_about_you_bytes}
          value={draft.about_you}
          onChange={(event) => update({ about_you: event.target.value })}
          rows={4}
        />
        <span className={styles.preferenceHelp} id={aboutId + "-limit"}>
          {copy.contextBytes(aboutBytes, limits.max_about_you_bytes)}
        </span>
      </div>
    </>
  );
}
