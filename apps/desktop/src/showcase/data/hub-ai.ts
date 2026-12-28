import type { AgentCall } from "orbit-ui/bridge/generated/AgentCall";
import type { AgentOutcome } from "orbit-ui/bridge/generated/AgentOutcome";
import type { AiFunction } from "orbit-ui/bridge/generated/AiFunction";
import type { AiModel } from "orbit-ui/bridge/generated/AiModel";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";

// The AI of an invented hub, as the first run reads it: everything on the hub
// with its operator's models, and a server of the person's beside it.

function fn(id: string, capability: string, code: string): AiFunction {
  const material = capability === "text" ? "text" : "audio";
  return {
    id,
    provider_id: "operator",
    model: "modelo-del-hub",
    capability,
    privacy: "",
    privacy_copies: [{ code, material }],
  };
}

const hub: AiProvider = {
  id: "hub",
  name: "On your hub",
  kind: "hub",
  base_url: null,
  key_configured: false,
  models: [{ id: "whisper", capabilities: ["transcription", "word_timestamps"] }],
};

/** A server that writes, listens and speaks. */
export const cedro: AiProvider = {
  id: "local-cedro",
  name: "Cedro",
  kind: "local",
  base_url: "http://cedro.example.test/v1",
  key_configured: false,
  models: [
    { id: "cedro-pluma", capabilities: ["text", "tools"] },
    { id: "cedro-oido", capabilities: ["transcription"] },
    { id: "cedro-actas", capabilities: ["transcription", "word_timestamps"] },
    { id: "cedro-voz", capabilities: ["speech"] },
  ],
};

/** The hub's AI with nothing to choose: its voice is the one named here. */
export function hubAI(change: Partial<AiSettings> = {}): AiSettings {
  return {
    providers: [hub, cedro],
    functions: [
      fn("meeting_transcription", "word_timestamps", "hub"),
      fn("listening", "transcription", "hub"),
      fn("meeting_notes", "text", "hub"),
      fn("vault", "text", "hub"),
    ],
    voices: [{ id: "roble", provider_id: cedro.id, model: "cedro-voz", voice: "roble" }],
    default_voice_id: "roble",
    ...change,
  };
}

/** A hub without other providers, a model for Notas or a voice. */
export const unfinishedAI = hubAI({
  providers: [hub],
  functions: hubAI().functions.map((each) =>
    each.id === "vault" ? fn("vault", "text", "unconfigured") : each,
  ),
  voices: [],
  default_voice_id: undefined,
});

/** The models the hub finds with an Anthropic key. */
const HAIKU: AiModel[] = [{ id: "claude-haiku", capabilities: ["text"] }];

/** Answers the reads with `settings`, and connects what the person connects. */
export function hubAnswers(settings: AiSettings) {
  let now = settings;
  return (call: AgentCall): { outcome: AgentOutcome } | null => {
    if (call.call === "ai_provider_save") {
      const { api_key, models = HAIKU, ...provider } = call.provider;
      const saved = { ...provider, id: call.provider_id, key_configured: Boolean(api_key), models };
      now = { ...now, providers: [...now.providers, saved] };
    }
    return call.call.startsWith("ai_")
      ? { outcome: { outcome: "ai_settings", settings: now } }
      : null;
  };
}
