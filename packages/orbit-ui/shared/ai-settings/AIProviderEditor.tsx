import { Select } from "../../design/Select";
import { useCopy } from "../../i18n/CopyProvider";
import type { AiProvider } from "../../bridge/generated/AiProvider";
import { Button } from "../../design/Button";

import { ProviderFields } from "./ProviderFields";
import { List, Row } from "../SettingsLayout";
import type { useAISettings } from "./use-ai-settings";
import { useProviderForm } from "./use-provider-form";
import styles from "../SettingsLayout.module.css";

type View = ReturnType<typeof useAISettings>;
type Props = { view: View; existing?: AiProvider; onClose: () => void };

export function AIProviderEditor(props: Props) {
  const inlineCopy = useCopy().settingsInline;
  const copy = useCopy().extras.aiCopy;
  const { view, existing, onClose } = props;
  const form = useProviderForm(props);
  const { setKey, kind, setKind } = form;
  const save = async () => {
    if ((await form.save()) !== null) onClose();
  };
  return (
    <List busy={view.busy}>
      <Row title={inlineCopy.provider}>
        <Select
          className={styles.select}
          disabled={view.busy || existing !== undefined}
          label={inlineCopy.providerType}
          labelHidden
          onChange={setKind}
          options={[
            { value: "local", label: copy.local },
            { value: "openrouter", label: inlineCopy.openRouter },
            { value: "api", label: copy.api },
            { value: "anthropic", label: inlineCopy.anthropic },
          ]}
          value={kind}
        />
        <ProviderFields
          busy={view.busy}
          form={form}
          keyHelp={form.keyRequired ? undefined : copy.keyHelp}
          keyRequired={form.keyRequired}
        />
        <Button disabled={view.busy || !form.ready} onClick={() => void save()}>
          {view.busy ? copy.saving : copy.save}
        </Button>
        <Button
          disabled={view.busy}
          variant="ghost"
          onClick={() => {
            setKey("");
            onClose();
          }}
        >
          {inlineCopy.cancel}
        </Button>
        {view.error.length > 0 && <p role="alert">{view.error}</p>}
      </Row>
    </List>
  );
}
