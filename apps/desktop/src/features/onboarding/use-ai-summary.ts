import type { Agent } from "orbit-ui/bridge/generated/Agent";
import { useCopy } from "orbit-ui/i18n/CopyProvider";
import { functionsOf, missingOf, placeOf, voiceOf, type AIView } from "./hub-ai";

/** How a row of «Lo que has configurado» is left; `wait`, still being read. */
export type Tone = "ok" | "warn" | "wait";

/**
 * How the hub's AI is left. Where it is done is said only as the hub says it:
 * of a voice chosen here, or a code this Mac does not place, it says nothing.
 */
export function useAISummary(
  ai: AIView,
  agents: readonly Agent[],
  paired: boolean,
): { tone: Tone; value: string } {
  const { onboarding, onboardingInline: copy } = useCopy();
  if (!paired) return { tone: "warn", value: onboarding.needsHub };
  if (ai.settings === null)
    return ai.error === ""
      ? { tone: "wait", value: copy.reading }
      : { tone: "warn", value: copy.summary.unread };
  const missing = missingOf(ai.settings, agents);
  if (missing.length > 0) return { tone: "warn", value: copy.summary.missing(missing) };
  const places = functionsOf(ai.settings).map(placeOf);
  if (places.includes("outside")) return { tone: "ok", value: copy.summary.partlyOutside };
  const inHub =
    places.every((place) => place === "hub") && voiceOf(ai.settings, agents)?.state !== "chosen";
  return { tone: "ok", value: inHub ? copy.summary.inHub : copy.summary.ready };
}
