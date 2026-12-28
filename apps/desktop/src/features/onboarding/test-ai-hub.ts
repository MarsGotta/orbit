import type { AgentCall } from "orbit-ui/bridge/generated/AgentCall";
import type { AgentOutcome } from "orbit-ui/bridge/generated/AgentOutcome";
import type { AiFunction } from "orbit-ui/bridge/generated/AiFunction";
import type { AiModel } from "orbit-ui/bridge/generated/AiModel";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import type { AgentPort } from "orbit-ui/shared/agent/agent-port";

// The hub's AI as its registry answers (`server/orbit_hub/ai/registry.py`),
// with invented providers: it keeps what it is sent and says it back.

const AUDIO = ["meeting_transcription", "listening"];

/** One of the hub's functions, by the codes its privacy line carries. */
export function fn(id: string, ...codes: string[]): AiFunction {
  const material = AUDIO.includes(id) ? "audio" : "text";
  return {
    id,
    provider_id: "operator",
    model: "invented",
    capability:
      id === "meeting_transcription"
        ? "word_timestamps"
        : id === "listening"
          ? "transcription"
          : id === "assistants"
            ? "tools"
            : "text",
    privacy: `privacy of ${id}`,
    privacy_copies: codes.map((code) => ({ code, material, destination: "Cedro" })),
  };
}

export const HUB: AiProvider = {
  id: "hub",
  name: "On your hub",
  kind: "hub",
  base_url: null,
  key_configured: false,
  models: [{ id: "whisper", capabilities: ["transcription", "word_timestamps"] }],
};

export const CEDRO: AiProvider = {
  id: "local-cedro",
  name: "Cedro",
  kind: "local",
  base_url: "http://127.0.0.1:8080/v1",
  key_configured: false,
  models: [{ id: "cedro-voz", capabilities: ["speech"] }],
};

/** Everything on the hub, and a voice already chosen. */
export function inHub(change: Partial<AiSettings> = {}): AiSettings {
  return {
    providers: [HUB, CEDRO],
    functions: [
      fn("meeting_transcription", "hub"),
      fn("listening", "hub"),
      fn("meeting_notes", "hub"),
      fn("vault", "hub"),
      fn("assistants", "unconfigured"),
    ],
    voices: [{ id: "roble", provider_id: CEDRO.id, model: "cedro-voz", voice: "roble" }],
    default_voice_id: "roble",
    ...change,
  };
}

const refused = (code: string): AgentOutcome => ({
  outcome: "refused",
  refusal: { code, status: 400, numbers: {} },
});

export interface HubOptions {
  /** The models the hub finds at a new provider, unless the person names them. */
  models?: AiModel[];
  /** The code the hub refuses a call with, or `"lost"`: it keeps the change and its answer never arrives. */
  fails?: (call: AgentCall) => string | undefined;
}

export function aiHub(first: AiSettings, { models = [], fails }: HubOptions = {}) {
  let settings = first;
  const calls: AgentCall[] = [];
  const keep = (change: Partial<AiSettings>) => {
    settings = { ...settings, ...change };
  };
  const apply = (call: AgentCall) => {
    if (call.call === "ai_provider_save") {
      const { api_key, models: named, ...provider } = call.provider;
      const saved = {
        ...provider,
        id: call.provider_id,
        key_configured: api_key !== undefined,
        models: named ?? models,
      };
      keep({ providers: [...settings.providers.filter(({ id }) => id !== saved.id), saved] });
    }
    if (call.call === "ai_function_save")
      keep({
        functions: settings.functions.map((each) =>
          each.id === call.function
            ? { ...fn(each.id, "network"), ...call.choice, capability: each.capability }
            : each,
        ),
      });
    if (call.call === "ai_voice_save")
      keep({ voices: [...(settings.voices ?? []), { id: call.voice_id, ...call.voice }] });
    if (call.call === "ai_default_voice") keep({ default_voice_id: call.voice_id ?? undefined });
  };
  const port: AgentPort = async (call) => {
    calls.push(call);
    if (!call.call.startsWith("ai_")) return { call, outcome: { outcome: "done" } };
    const failure = fails?.(call);
    if (failure !== undefined && failure !== "lost") return { call, outcome: refused(failure) };
    apply(call);
    if (failure === "lost") throw new Error("the answer never arrived");
    return { call, outcome: { outcome: "ai_settings", settings } };
  };
  return {
    port,
    calls,
    /** What was asked of the hub's AI after the first read, in order. */
    orders: () => calls.filter(({ call }) => call.startsWith("ai_") && call !== "ai_settings"),
    reads: () => calls.filter(({ call }) => call === "ai_settings").length,
  };
}
