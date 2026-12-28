import type { Agent } from "orbit-ui/bridge/generated/Agent";
import type { AiFunction } from "orbit-ui/bridge/generated/AiFunction";
import type { AiModel } from "orbit-ui/bridge/generated/AiModel";
import type { AiProvider } from "orbit-ui/bridge/generated/AiProvider";
import type { AiSettings } from "orbit-ui/bridge/generated/AiSettings";
import type { OrbitVoiceInput } from "orbit-ui/bridge/generated/OrbitVoiceInput";
import { getCopy } from "orbit-ui/i18n";
import { lookupCopy } from "orbit-ui/i18n/lookup";
import type { useAISettings } from "orbit-ui/shared/ai-settings/use-ai-settings";

export type AIView = ReturnType<typeof useAISettings>;

/** Where a function's data is processed, as the hub's privacy codes place it. */
export type Place = "hub" | "outside" | "unconfigured" | "unsaid";

/** Any code that is not one of these (or no code, from an older hub) places nothing. */
export function placeOf(fn: AiFunction): Place {
  const codes = (fn.privacy_copies ?? []).map((copy) => copy.code);
  if (codes.some((code) => code === "network" || code === "openrouter")) return "outside";
  if (codes.includes("unconfigured")) return "unconfigured";
  return codes.length > 0 && codes.every((code) => code === "hub") ? "hub" : "unsaid";
}

/**
 * The functions the first run shows, in the hub's order. The assistants choose
 * their own models, and a hub that keeps voices has no function for speaking.
 */
export function functionsOf(settings: AiSettings): AiFunction[] {
  return settings.functions.filter(
    (fn) => fn.id !== "assistants" && (fn.id !== "speech" || settings.voices === undefined),
  );
}

export const functionName = (id: string) => lookupCopy(getCopy().extras.aiCopy.functions, id) ?? id;

export type Voice = { state: "chosen"; voice: string } | { state: "per-assistant" | "unchosen" };

/** The assistants' voice: the hub's default, each one's own, or none. Undefined on an older hub. */
export function voiceOf(settings: AiSettings, agents: readonly Agent[]): Voice | undefined {
  if (settings.voices === undefined) return undefined;
  const chosen = settings.voices.find((voice) => voice.id === settings.default_voice_id);
  if (chosen !== undefined) {
    const provider = settings.providers.find((each) => each.id === chosen.provider_id);
    return {
      state: "chosen",
      voice: `${chosen.voice} · ${provider?.name ?? chosen.provider_id}`,
    };
  }
  return { state: agents.some((agent) => agent.voice === true) ? "per-assistant" : "unchosen" };
}

/** What is still to choose, by name. */
export function missingOf(settings: AiSettings, agents: readonly Agent[]): string[] {
  const names = functionsOf(settings)
    .filter((fn) => placeOf(fn) === "unconfigured")
    .map((fn) => functionName(fn.id));
  return voiceOf(settings, agents)?.state === "unchosen"
    ? [...names, functionName("speech")]
    : names;
}

/** What one model of a provider is chosen for: writing, listening or speaking. */
export type Skill = "write" | "listen" | "speak";
export const SKILLS: Skill[] = ["write", "listen", "speak"];

/** One thing a provider can be given to do. Orbit's voice is not a function of the hub. */
export interface Job {
  id: string;
  capability: string;
  skill: Skill;
  voice: boolean;
}

function skillOf(capability: string): Skill | undefined {
  if (capability === "text") return "write";
  if (capability === "transcription" || capability === "word_timestamps") return "listen";
  return capability === "speech" ? "speak" : undefined;
}

export const can = (model: AiModel, capability: string) => model.capabilities.includes(capability);

/** What some model of `provider` can do, in the hub's order and the voice last. */
export function jobsFor(settings: AiSettings, provider: AiProvider): Job[] {
  const all = functionsOf(settings).map((fn) => ({ ...fn, voice: false }));
  const voice = { id: "speech", capability: "speech", voice: true };
  return (settings.voices === undefined ? all : [...all, voice]).flatMap(
    ({ id, capability, voice }) => {
      const skill = skillOf(capability);
      return skill !== undefined && provider.models.some((model) => can(model, capability))
        ? [{ id, capability, skill, voice }]
        : [];
    },
  );
}

/**
 * Where what `skill` sends would go, said before it is saved. Which address is
 * the hub's own machine is the hub's rule: only the two clouds are known here.
 */
export function privacyOf(provider: AiProvider, skill: Skill): string {
  const copy = getCopy().onboardingInline;
  const material = skill === "listen" ? "audio" : "text";
  return provider.kind === "anthropic" || provider.kind === "openrouter"
    ? copy.leaves(provider.name, material)
    : copy.mayLeave(provider.name, material);
}

/** Saves a voice and makes it the assistants' default. `id` is its caller's, so a retry saves the same one. */
export async function saveVoice(view: AIView, id: string, voice: OrbitVoiceInput) {
  return (
    (await view.call({ call: "ai_voice_save", voice_id: id, voice }, true)) &&
    (await view.call({ call: "ai_default_voice", voice_id: id }, true))
  );
}
