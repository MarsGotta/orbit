import { formatQuantity } from "../locale";
export const aiCopy = {
  title: "AI",
  lead: "Your providers and the model for each job. Keys are stored encrypted on the hub.",
  agentModel: "Model",
  runtimeModel: "Runtime default",
  codexModelHelp: "Changes apply to new Codex conversations.",
  noToolsModels: "Add a model with tools in Settings › AI.",
  readingModels: "Reading available models…",
  voices: "Orbit voices",
  defaultVoice: "Default voice",
  noVoice: "No voice",
  addVoice: "Add voice",
  noSpeechProvider: "Add a provider with a speech model.",
  speechProvider: "Speech provider and model",
  voiceName: "Voice name at the provider",
  voice: "Voice",
  agentVoice: "This agent’s voice",
  useDefaultVoice: "Use the default voice",
  previewVoice: "Preview voice",
  voiceSample: "Hello. This is how my voice sounds in Orbit.",
  functions: {
    meeting_transcription: "Transcribe your meetings",
    listening: "Listen to your voice notes and calls",
    speech: "Voice for your assistants",
    meeting_notes: "Write the summary and note",
    vault: "Save what matters to Notes",
    assistants: "OpenAI-compatible assistants",
  } as const,
  capabilities: {
    text: "Text",
    tools: "Tools",
    transcription: "Transcript",
    word_timestamps: "Word timestamps",
    speech: "Voice",
  } as const,
  unavailable: "Couldn’t read AI settings. Check the connection to your hub.",
  saved: "Saved to the hub",
  providerName: "Provider name",
  baseUrl: "Base URL",
  key: "Key (optional)",
  requiredKey: "API key",
  keyHelp: "Leave empty to keep the key saved for the same URL. It never returns from the hub.",
  add: "Add a provider",
  save: "Check and save",
  saving: "Checking on the hub…",
  local: "Local AI",
  cloud: "Cloud, with a key",
  operator: "Operator configuration",
  api: "OpenAI-compatible API",
  model: "Model",
  modelsHelp:
    "Write each model as the API lists it and mark what it does. The hub checks it is in the catalogue but doesn’t try it.",
  addModel: "Add another model",
};

const aiRefusals: Record<string, string> = {
  ai_voice_missing: "The Orbit voice is no longer available",
  ai_voice_invalid: "The voice ID is invalid",
  ai_key_invalid: "The provider rejected the key",
  ai_key_missing: "Enter the provider’s API key",
  ai_anthropic_function_unsupported:
    "Anthropic is available for meeting notes and vault distillation",
  ai_anthropic_models_managed: "Anthropic models come from its catalogue",
  ai_provider_unreachable: "Couldn’t connect to the provider; check its URL",
  ai_invalid_catalog: "The provider returned an invalid model catalogue",
  ai_settings_invalid:
    "Check the provider’s name, URL, models and key. The URL requires HTTPS except on loopback, and must not include credentials, a query or a fragment",
  ai_settings_busy: "An AI check is already running; wait until it finishes",
  ai_provider_invalid: "Check the provider ID and URL. OpenRouter and Anthropic use fixed URLs",
  ai_provider_missing: "The selected provider isn’t configured",
  ai_capability_missing: "The model lacks the capability this function needs",
  ai_function_invalid: "This AI function doesn’t exist",
  ai_models_invalid: "Only change models returned by the provider",
};

export function aiRefusalText(
  refusal: import("../../bridge/generated/AgentRefusal").AgentRefusal,
): string | undefined {
  const n = refusal.numbers;
  // With numbers, an API's named models missing from its catalogue; without them,
  // a capability correction of a detected provider (local or OpenRouter).
  if (refusal.code === "ai_models_invalid" && n.count !== undefined)
    return `Models not in this API’s catalogue: ${formatQuantity(n.count)} of ${formatQuantity(n.named)}. The catalogue has ${formatQuantity(n.catalogue)}; write them as it lists them.`;
  switch (refusal.code) {
    case "ai_provider_timeout":
      return `The provider didn’t finish checking within ${formatQuantity(n.timeout_ms)} ms.`;
    case "ai_provider_http_error":
      return `The provider returned HTTP ${String(n.provider_status)}. Check its credit, quota or availability.`;
    case "ai_catalog_size":
      return `The catalogue has ${formatQuantity(n.count)} models; it must have between 1 and ${formatQuantity(n.max_count)}.`;
    case "ai_providers_full":
      return `There are ${formatQuantity(n.count)} providers; the maximum is ${formatQuantity(n.max_count)}.`;
    case "ai_voices_full":
      return `There are ${formatQuantity(n.count)} Orbit voices; the maximum is ${formatQuantity(n.max_count)}.`;
    case "ai_response_too_large":
    case "ai_registry_full":
      return `The settings or response take ${formatQuantity(n.bytes)} bytes; the maximum is ${formatQuantity(n.max_bytes)}.`;
    default:
      return Object.hasOwn(aiRefusals, refusal.code)
        ? `${aiRefusals[refusal.code]}${n.provider_status === undefined ? "" : ` (HTTP ${String(n.provider_status)})`}.`
        : undefined;
  }
}
