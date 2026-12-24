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
    return "No llegó a enviarse: se perdió la conexión con tu hub mientras salía.";
  const code = typeof data.code === "string" ? data.code : "not_reported";
  switch (code) {
    case "session_busy":
      return "No se envió: la conversación tiene otro turno en marcha, quizá desde otro Mac.";
    case "turn_outcome_unknown":
      return "No se envió: no se sabe cómo acabó el turno anterior, porque el corte no llegó a tiempo.";
    case "too_many_waiting_turns":
      return `No se envió: el hub tendría ${figure(data.count)} mensajes esperando en esta conversación y el máximo es ${figure(data.max)}.`;
    case "session_not_found":
      return "No se envió: la conversación ya no está en tu hub. Saldrá en esta conversación nueva.";
    default: {
      const said = hubRefusalText(code, numbers(data));
      return said === undefined
        ? `No se envió: el hub lo rechazó (${code}).`
        : `No se envió: ${said}.`;
    }
  }
}

/** The messages written while the agent works, above the composer. */
export function queueCopy() {
  return {
    title: "En cola",
    sendNow: "Enviar ya",
    remove: "Quitar",
    refused,
    /** «Enviar» with the queue at its ceiling, where its messages wait. */
    full: (total: number, max: number, elsewhere: number) =>
      elsewhere > 0
        ? `La cola está llena: ${figure(total)} de ${figure(max)} mensajes, ${figure(total - elsewhere)} en esta conversación y ${figure(elsewhere)} en otras. Envía uno ya o quita alguno.`
        : `La cola está llena: ${figure(total)} de ${figure(max)} mensajes en esta conversación. Envía uno ya o quita alguno.`,
    /** Under «En cola»: how many wait in other conversations, each removable here. */
    elsewhere: (count: number) =>
      count === 1
        ? "1 más espera en otra conversación"
        : `${figure(count)} más esperan en otras conversaciones`,
  };
}
