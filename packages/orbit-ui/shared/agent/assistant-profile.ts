import { getCopy } from "../../i18n";
import type { Agent } from "../../bridge/generated/Agent";
import type { AssistantColor } from "../../design/AssistantAvatar";

/**
 * What an assistant can do now, from what the hub last said of it
 * (hub-v1 «Assistants from Orbit»): fine, waiting for the person to sign
 * in, at its plan's limit, or not known yet. An account the hub has not
 * learned is unknown, never «signed in».
 */
export type Health =
  | { kind: "ok" }
  | { kind: "sign_in"; reason: "expired" | "signed_out"; vendor: string }
  | { kind: "limit"; until?: number }
  | { kind: "unknown" };

/** The hub's limit holds until its time passes; one without a time holds until the hub lifts it. */
export function healthOf(agent: Agent, nowMs: number): Health {
  if (agent.account === "expired" || agent.account === "signed_out")
    return {
      kind: "sign_in",
      reason: agent.account,
      vendor:
        getCopy().extras.vendorOf(agent.service) ??
        getCopy().extras.assistantsCopy.serviceName(agent.service) ??
        agent.name,
    };
  if (agent.limit !== undefined) {
    const until = agent.limit.until_ms;
    if (until === undefined) return { kind: "limit" };
    if (until > nowMs) return { kind: "limit", until };
  }
  if (agent.account === "unknown") return { kind: "unknown" };
  return { kind: "ok" };
}

/** The colour it has, or until someone chooses one the four in turn by position, as the hub does. */
export function colorOf(agent: Agent, agents: readonly Agent[]): AssistantColor {
  const chosen = /^c([1-4])$/.exec(agent.color ?? "")?.[1];
  if (chosen !== undefined) return Number(chosen) as AssistantColor;
  const position = Math.max(
    0,
    agents.findIndex((each) => each.id === agent.id),
  );
  return ((position % 4) + 1) as AssistantColor;
}
