import { Select } from "../../design/Select";
import { useCopy } from "../../i18n/CopyProvider";
import { Button } from "../../design/Button";
import { Field } from "../../design/Field";

import type { TranscriptionModel } from "../../bridge/generated/TranscriptionModel";
import type { AgentPort } from "../../shared/agent/agent-port";
import { Group, List, Row } from "../../shared/SettingsLayout";
import { useTranscriptionSettings } from "./use-transcription-settings";
import styles from "./SettingsView.module.css";

type View = ReturnType<typeof useTranscriptionSettings>;

function KeyField({ view }: { view: View }) {
  const copy = useCopy().extras.transcription;
  return (
    <Row title={copy.mai} help={copy.privacy}>
      <Field
        label={copy.key}
        type="password"
        autoComplete="off"
        value={view.key}
        help={view.settings?.key_configured === true ? copy.keyStored : copy.keyHelp}
        disabled={view.busy}
        onChange={(event) => view.setKey(event.target.value)}
      />
    </Row>
  );
}

export function TranscriptionSettings({ agent }: { agent?: AgentPort }) {
  const copy = useCopy().extras.transcription;
  const view = useTranscriptionSettings({ agent });
  return (
    <Group label={copy.title} help={copy.scope}>
      <List busy={view.busy}>
        <Row title={copy.label}>
          {view.settings ? (
            <Select
              className={styles.select}
              disabled={view.busy}
              label={copy.label}
              labelHidden
              onChange={(value) => {
                view.setModel(value as TranscriptionModel);
                view.setFeedback("");
              }}
              options={[
                { value: "whisper", label: copy.whisper },
                { value: "mai", label: copy.mai },
              ]}
              value={view.model}
            />
          ) : (
            <p>{view.error || (agent ? copy.loading : copy.unavailable)}</p>
          )}
        </Row>
        {view.model === "mai" && <KeyField view={view} />}
        <Row
          title={
            <Button disabled={!view.settings || view.busy} onClick={() => void view.save()}>
              {view.busy ? copy.saving : copy.save}
            </Button>
          }
        >
          {view.error && <p role="alert">{view.error}</p>}
          {view.feedback && <p role="status">{view.feedback}</p>}
        </Row>
      </List>
    </Group>
  );
}
