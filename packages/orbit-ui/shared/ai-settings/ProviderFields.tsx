import { Field, type FieldProps } from "../../design/Field";
import { useCopy } from "../../i18n/CopyProvider";
import {
  MAX_AI_PROVIDER_KEY_CHARS,
  MAX_AI_PROVIDER_NAME_CHARS,
  MAX_AI_PROVIDER_URL_CHARS,
} from "./ai-limits";
import { ApiModels } from "./ApiModels";
import type { ProviderForm } from "./use-provider-form";

interface Props {
  form: ProviderForm;
  busy: boolean;
  keyHelp?: string;
  keyRequired: boolean;
  size?: FieldProps["size"];
}

function EndpointFields({ form, busy, size }: Pick<Props, "form" | "busy" | "size">) {
  const copy = useCopy().extras.aiCopy;
  return (
    <>
      <Field
        disabled={busy}
        size={size}
        label={copy.providerName}
        value={form.name}
        maxLength={MAX_AI_PROVIDER_NAME_CHARS}
        onChange={(e) => form.setName(e.target.value)}
      />
      <Field
        disabled={busy}
        size={size}
        label={copy.baseUrl}
        value={form.url}
        type="url"
        maxLength={MAX_AI_PROVIDER_URL_CHARS}
        onChange={(e) => form.setUrl(e.target.value)}
      />
    </>
  );
}

/** The fields of a provider, by its kind: where it is, its key and its models. */
export function ProviderFields({ form, busy, keyHelp, keyRequired, size }: Props) {
  const copy = useCopy().extras.aiCopy;
  return (
    <>
      {form.endpoint && <EndpointFields busy={busy} form={form} size={size} />}
      <Field
        disabled={busy}
        size={size}
        label={keyRequired ? copy.requiredKey : copy.key}
        help={keyHelp}
        value={form.key}
        type="password"
        autoComplete="off"
        maxLength={MAX_AI_PROVIDER_KEY_CHARS}
        onChange={(e) => form.setKey(e.target.value)}
      />
      {form.kind === "api" && (
        <ApiModels models={form.models} onChange={form.setModels} busy={busy} />
      )}
    </>
  );
}
