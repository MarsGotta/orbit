import { numberFormat } from "../locale";
import { count, text, type Numbers } from "./refusalNumbers";

const figure = numberFormat().format;

export const agentModelRefusals: Record<string, (numbers: Numbers) => string | undefined> = {
  agent_model_id_length: (n) => {
    const size = count(n, "characters");
    const min = count(n, "min_characters");
    const max = count(n, "max_characters");
    if (size === undefined || min === undefined || max === undefined) return undefined;
    return `The model ID has ${figure(size)} characters. It needs ${figure(min)} to ${figure(max)}.`;
  },
  agent_model_id_encoding: (n) => {
    const size = count(n, "characters");
    return size === undefined
      ? undefined
      : `The model ID has ${figure(size)} characters and contains invalid Unicode.`;
  },
  agent_model_not_offered: (n) => {
    const model = text(n, "model");
    const models = count(n, "count");
    if (model === undefined || models === undefined) return undefined;
    return `“${model}” is outside the ${figure(models)} models available for this assistant.`;
  },
  agent_model_in_use: (n) => {
    const model = text(n, "model");
    const agents = count(n, "count");
    if (model === undefined || agents === undefined) return undefined;
    return `${figure(agents)} assistants use “${model}”. Change their models before removing it or its tools capability.`;
  },
  agent_model_managed_externally: () => "This assistant chooses its own model.",
  agent_model_adapter_missing: () =>
    "The Codex runtime is missing. Check its installation on the hub.",
  agent_model_catalogue_rpc: (n) => {
    const code = count(n, "rpc_code");
    return code === undefined
      ? "Codex refused to list its models."
      : `Codex refused to list its models (RPC ${figure(code)}).`;
  },
  agent_model_catalogue_timeout: (n) => {
    const deadline = count(n, "timeout_ms");
    return deadline === undefined
      ? undefined
      : `Codex did not list its models within ${figure(deadline / 1000)} seconds.`;
  },
  agent_model_catalogue_invalid: (n) => {
    const models = count(n, "count");
    return models === undefined
      ? undefined
      : `The Codex catalogue was invalid after reading ${figure(models)} model entries.`;
  },
  agent_model_catalogue_too_large: (n) => {
    const models = count(n, "count");
    const max = count(n, "max_count");
    return models === undefined || max === undefined
      ? undefined
      : `Codex listed ${figure(models)} models. Orbit can show up to ${figure(max)}.`;
  },
  agent_models_busy: (n) => {
    const processes = count(n, "processes");
    const listings = count(n, "catalogues");
    const max = count(n, "max_processes");
    if (processes === undefined || listings === undefined || max === undefined) return undefined;
    return `Codex is busy (${figure(processes)} conversation processes, ${figure(listings)} model listings, maximum ${figure(max)} processes).`;
  },
};
