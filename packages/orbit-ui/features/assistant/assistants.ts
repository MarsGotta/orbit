import { getCopy } from "../../i18n";
import type { Agent } from "../../bridge/generated/Agent";
import { healthOf } from "../../shared/agent/assistant-profile";

/** The amber words at the right of its row in «Tus asistentes», when something is wrong. */
export function rowWarning(agent: Agent, nowMs: number): string | null {
  const health = healthOf(agent, nowMs);
  if (health.kind === "sign_in") return getCopy().extras.assistantsCopy.rowSignIn;
  if (health.kind === "limit")
    return health.until === undefined
      ? getCopy().extras.assistantsCopy.rowLimit
      : getCopy().extras.assistantsCopy.rowUntil(health.until);
  return null;
}

/**
 * Its status under its name: available (with the plan's usage only when
 * the provider reported it), or what stops it. Unknown says nothing.
 */
export function statusLine(
  agent: Agent,
  nowMs: number,
): { tone: "ok" | "warn"; text: string } | null {
  const health = healthOf(agent, nowMs);
  switch (health.kind) {
    case "sign_in":
      return {
        tone: "warn",
        text:
          health.reason === "expired"
            ? getCopy().extras.assistantsCopy.expired(health.vendor)
            : getCopy().extras.assistantsCopy.signedOut(health.vendor),
      };
    case "limit":
      return {
        tone: "warn",
        text:
          health.until === undefined
            ? getCopy().extras.assistantsCopy.limitUnknown
            : getCopy().extras.assistantsCopy.limitUntil(health.until, nowMs),
      };
    case "unknown":
      return null;
    case "ok":
      if (agent.usage !== undefined)
        return {
          tone: "ok",
          text: getCopy().extras.assistantsCopy.availableUsage(
            Math.round(agent.usage.used_percent),
            agent.usage.window,
          ),
        };
      return {
        tone: "ok",
        text:
          agent.service === "hermes"
            ? getCopy().extras.assistantsCopy.availableHub
            : getCopy().extras.assistantsCopy.available,
      };
  }
}

/** Why the composer cannot send to this assistant now; what is written stays. */
export function composerBlock(agent: Agent | undefined, nowMs: number): string | null {
  if (agent === undefined) return null;
  const health = healthOf(agent, nowMs);
  if (health.kind === "sign_in")
    return getCopy().extras.assistantsCopy.composerSignIn(agent.name, health.vendor);
  if (health.kind === "limit")
    return getCopy().extras.assistantsCopy.composerLimit(agent.name, health.until);
  return null;
}

/** The profile name fits beside the service and status, and stays short for the wake phrase. */
export const NAME_MAX = 24;
/** The design budgets one line under the name for the profile description. */
export const DESCRIPTION_MAX = 90;

function hasCombiningClass(character: string): boolean {
  // NFD preserves class-zero characters as boundaries. Any nonzero class
  // reorders against class 240 (U+0345) or class 1 (U+0334).
  const afterHigh = "\u0345" + character;
  const beforeLow = character + "\u0334";
  return afterHigh.normalize("NFD") !== afterHigh || beforeLow.normalize("NFD") !== beforeLow;
}

function foldCase(character: string): string {
  // JS has no casefold. Round-trip each scalar so expansions such as ẞ → ß → SS
  // match Python without applying word-final casing. Dotless i and Cherokee
  // have special folds in Unicode's default case folding.
  if (character === "ı") return character;
  if (/\p{Script=Cherokee}/u.test(character)) return character.toUpperCase();
  return character.toLowerCase().toUpperCase().toLowerCase();
}

/** Match the hub's spoken name key, including compatibility forms and whitespace. */
export function nameKey(name: string): string {
  return Array.from(name.normalize("NFKD"))
    .filter((character) => !hasCombiningClass(character))
    .map((character) =>
      // Python also treats these four information separators as whitespace.
      character >= "\u001c" && character <= "\u001f" ? " " : foldCase(character),
    )
    .join("")
    .replace(/\p{White_Space}+/gu, " ")
    .replace(/^ | $/g, "");
}

/** What is wrong with a name for `agentId`, or null; the hub checks the same. */
export function profileProblem(
  name: string,
  agentId: string,
  agents: readonly Agent[],
): "empty" | "too_long" | "taken" | null {
  const trimmed = name.trim();
  if (trimmed === "") return "empty";
  if (Array.from(trimmed).length > NAME_MAX) return "too_long";
  const key = nameKey(trimmed);
  if (agents.some((agent) => agent.id !== agentId && nameKey(agent.name) === key)) return "taken";
  return null;
}
