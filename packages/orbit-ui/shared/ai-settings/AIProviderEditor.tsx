import { Select } from "../../design/Select";
import { getCopy } from "../../i18n";
import { useCopy } from "../../i18n/CopyProvider";
import { useState } from "react";
import type { AiModel } from "../../bridge/generated/AiModel";
import type { AiProvider } from "../../bridge/generated/AiProvider";
import { Button } from "../../design/Button";
import { Field } from "../../design/Field";

import {
  MAX_AI_PROVIDER_NAME_CHARS,
  MAX_AI_PROVIDER_URL_CHARS,
  MAX_AI_PROVIDER_KEY_CHARS,
} from "./ai-limits";
import { ApiModels } from "./ApiModels";
import { List, Row } from "../SettingsLayout";
import type { useAISettings } from "./use-ai-settings";
import styles from "../SettingsLayout.module.css";

type View = ReturnType<typeof useAISettings>;
const routerUrl = "https://openrouter.ai/api/v1";
const ANTHROPIC_URL = "https://api.anthropic.com/v1";

type Props = { view: View; existing?: AiProvider; onClose: () => void };

function newProviderId(kind: string): string {
  if (kind === "openrouter" || kind === "anthropic") return kind;
  return `${kind === "api" ? "api" : "local"}-${window.crypto.randomUUID()}`;
}

function useProviderForm({ view, existing, onClose }: Props) {
  const [name, setName] = useState(existing?.name ?? "");
  const [url, setUrl] = useState(existing?.base_url ?? "");
  const [key, setKey] = useState("");
  const [kind, setKind] = useState(existing?.kind ?? "local");
  const [models, setModels] = useState<AiModel[]>(
    existing?.kind === "api" ? existing.models : [{ id: "", capabilities: [] }],
  );
  const endpoint = kind === "local" || kind === "api";
  const keyRequired = kind === "anthropic" && existing?.key_configured !== true;
  const named = models
    .map((model) => ({ ...model, id: model.id.trim() }))
    .filter((model) => model.id.length > 0);
  const ready =
    (!keyRequired || key.trim().length > 0) &&
    (!endpoint ||
      (name.trim().length > 0 && url.trim().length > 0 && (kind !== "api" || named.length > 0)));
  const save = async () => {
    const copy = getCopy().settingsInline;
    const fixed =
      kind === "anthropic"
        ? { name: copy.anthropic, base_url: ANTHROPIC_URL }
        : kind === "openrouter"
          ? { name: copy.openRouter, base_url: routerUrl }
          : { name, base_url: url };
    const ok = await view.call({
      call: "ai_provider_save",
      provider_id: existing?.id ?? newProviderId(kind),
      provider: {
        ...fixed,
        kind,
        ...(key.length > 0 ? { api_key: key } : {}),
        ...(kind === "api" ? { models: named } : {}),
      },
    });
    setKey("");
    if (ok) onClose();
  };
  return {
    name,
    setName,
    url,
    setUrl,
    key,
    setKey,
    kind,
    setKind,
    models,
    setModels,
    endpoint,
    keyRequired,
    ready,
    save,
  };
}
type Form = ReturnType<typeof useProviderForm>;

function EndpointFields({ form, busy }: { form: Form; busy: boolean }) {
  const copy = useCopy().extras.aiCopy;
  return (
    <>
      <Field
        disabled={busy}
        label={copy.providerName}
        value={form.name}
        maxLength={MAX_AI_PROVIDER_NAME_CHARS}
        onChange={(e) => form.setName(e.target.value)}
      />
      <Field
        disabled={busy}
        label={copy.baseUrl}
        value={form.url}
        type="url"
        maxLength={MAX_AI_PROVIDER_URL_CHARS}
        onChange={(e) => form.setUrl(e.target.value)}
      />
    </>
  );
}

export function AIProviderEditor(props: Props) {
  const inlineCopy = useCopy().settingsInline;
  const copy = useCopy().extras.aiCopy;
  const { view, existing, onClose } = props;
  const form = useProviderForm(props);
  const { key, setKey, kind, setKind, save } = form;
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
        {form.endpoint && <EndpointFields form={form} busy={view.busy} />}
        <Field
          disabled={view.busy}
          label={form.keyRequired ? copy.requiredKey : copy.key}
          help={form.keyRequired ? undefined : copy.keyHelp}
          value={key}
          type="password"
          autoComplete="off"
          maxLength={MAX_AI_PROVIDER_KEY_CHARS}
          onChange={(e) => setKey(e.target.value)}
        />
        {kind === "api" && (
          <ApiModels models={form.models} onChange={form.setModels} busy={view.busy} />
        )}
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
