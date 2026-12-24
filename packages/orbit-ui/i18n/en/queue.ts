import { numberFormat } from "../locale";
import { hubRefusalText } from "./hubRefusals";

/** The refusal a queued message came back with: the turn's notice, its hub code and numbers. */
export interface QueueCause {
  code: string;
  data?: Record<string, unknown>;
}

function figure(value: unknown): string {
  const amount = typeof value === "number" ? value : Number(value);
  return Number.isFinite(amount) ? numberFormat().format(amount) : String(value);
}

/** Its numbers as the hub's refusal copy reads them. */
function numbers(data: Record<string, unknown>): Record<string, number | undefined> {
  return Object.fromEntries(
    Object.entries(data).map(([key, value]) => {
      const amount = typeof value === "number" ? value : Number(value);
      return [key, Number.isFinite(amount) ? amount : undefined];
    }),
  );
}

/** Why the hub did not take a message that left the queue, in the person's words. */
function refused(cause: QueueCause): string {
  const data = cause.data ?? {};
  if (cause.code === "assistant_turn_lost_by_disconnect")
    return "Not sent: the connection to your hub was lost as it left.";
  const code = typeof data.code === "string" ? data.code : "not_reported";
  switch (code) {
    case "session_busy":
      return "Not sent: this conversation has another turn under way, perhaps from another Mac.";
    case "turn_outcome_unknown":
      return "Not sent: nobody knows how the previous turn ended, because the interruption did not arrive in time.";
    case "too_many_waiting_turns":
      return `Not sent: the hub would have ${figure(data.count)} messages waiting in this conversation, and the maximum is ${figure(data.max)}.`;
    case "session_not_found":
      return "Not sent: this conversation is no longer on your hub. It will go in this new conversation.";
    default: {
      const said = hubRefusalText(code, numbers(data));
      return said === undefined ? `Not sent: the hub refused it (${code}).` : `Not sent: ${said}.`;
    }
  }
}

/** The messages written while the agent works, above the composer. */
export function queueCopy() {
  return {
    title: "Queued",
    sendNow: "Send now",
    remove: "Remove",
    refused,
    /** «Send» with the queue at its ceiling, where its messages wait. */
    full: (total: number, max: number, elsewhere: number) =>
      elsewhere > 0
        ? `The queue is full: ${figure(total)} of ${figure(max)} messages, ${figure(total - elsewhere)} in this conversation and ${figure(elsewhere)} in others. Send one now or remove one.`
        : `The queue is full: ${figure(total)} of ${figure(max)} messages in this conversation. Send one now or remove one.`,
    /** Under «Queued»: how many wait in other conversations, each removable here. */
    elsewhere: (count: number) =>
      count === 1
        ? "1 more is waiting in another conversation"
        : `${figure(count)} more are waiting in other conversations`,
  };
}
