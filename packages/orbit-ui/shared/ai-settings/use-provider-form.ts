import { useState } from "react";
import type { AiModel } from "../../bridge/generated/AiModel";
import type { AiProvider } from "../../bridge/generated/AiProvider";
import { getCopy } from "../../i18n";
import type { useAISettings } from "./use-ai-settings";

const routerUrl = "https://openrouter.ai/api/v1";
const ANTHROPIC_URL = "https://api.anthropic.com/v1";

interface Options {
  view: ReturnType<typeof useAISettings>;
  existing?: AiProvider;
  /** What a new one is to begin with. */
  kind?: string;
}

function newProviderId(kind: string): string {
  if (kind === "openrouter" || kind === "anthropic") return kind;
  return `${kind === "api" ? "api" : "local"}-${window.crypto.randomUUID()}`;
}

/**
 * A provider being connected: its fields, whether they are enough to send, and
 * saving it on the hub. Ajustes › IA and the first run fill it in; each says
 * in its own way what follows.
 */
export function useProviderForm({ view, existing, kind: first = "local" }: Options) {
  const [name, setName] = useState(existing?.name ?? "");
  const [url, setUrl] = useState(existing?.base_url ?? "");
  const [key, setKey] = useState("");
  const [kind, setKind] = useState(existing?.kind ?? first);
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
  /** The saved provider's id, or null when the hub did not take it: the key goes either way. */
  const save = async (): Promise<string | null> => {
    const copy = getCopy().settingsInline;
    const fixed =
      kind === "anthropic"
        ? { name: copy.anthropic, base_url: ANTHROPIC_URL }
        : kind === "openrouter"
          ? { name: copy.openRouter, base_url: routerUrl }
          : { name, base_url: url };
    const id = existing?.id ?? newProviderId(kind);
    const ok = await view.call({
      call: "ai_provider_save",
      provider_id: id,
      provider: {
        ...fixed,
        kind,
        ...(key.length > 0 ? { api_key: key } : {}),
        ...(kind === "api" ? { models: named } : {}),
      },
    });
    setKey("");
    return ok ? id : null;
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
export type ProviderForm = ReturnType<typeof useProviderForm>;
