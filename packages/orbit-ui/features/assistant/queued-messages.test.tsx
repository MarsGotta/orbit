import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { AppCommand } from "../../bridge/generated";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { ChatSnapshot } from "../../bridge/generated/ChatSnapshot";
import type { QueuedMessage } from "../../bridge/generated/QueuedMessage";
import { configureCopy } from "../../i18n";
import { CopyProvider } from "../../i18n/CopyProvider";
import { AssistantComposer } from "./AssistantComposer";
import { withEndedTurn } from "./conversation";

// What the person sent while Deimos worked waits above the box, «En cola»,
// each message with «Enviar ya» and «Quitar». Texts and files are invented.

const working: ChatSnapshot = {
  turn: [],
  pending: null,
  session_id: "conversacion-a",
  voice: { level: 0, state: "idle" },
  activity: "responding",
};

function message(id: string, text: string, extra: Partial<QueuedMessage> = {}): QueuedMessage {
  return { id, text, at_ms: 1, session_id: "conversacion-a", ...extra };
}

function shown(chat: ChatSnapshot, language: "es" | "en" = "es") {
  configureCopy(language, [language], "Deimos");
  const sent: AppCommand[] = [];
  const send = (command: AppCommand) => {
    sent.push(command);
    return Promise.resolve(true);
  };
  render(
    <CopyProvider choice={language}>
      <AssistantComposer chat={chat} daemonReady hub="online" paired send={send} />
    </CopyProvider>,
  );
  return sent;
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  configureCopy("system", ["es-ES"], "Deimos");
});

describe("the queue above the composer", () => {
  it.each([
    ["es", "En cola", "Enviar ya", "Quitar", "Lo que envíes se pondrá en cola."],
    ["en", "Queued", "Send now", "Remove", "What you send will be queued."],
  ] as const)(
    "lists what waits in %s, with send now and remove",
    (language, title, now, remove, line) => {
      const sent = shown(
        {
          ...working,
          queued: [
            message("q-1", "Primera cosa que esperar"),
            message("q-2", "Segunda cosa", {
              attachments: [
                {
                  id: "f-1",
                  name: "plano-inventado.png",
                  kind: "image",
                  mime: "image/png",
                  bytes: 10,
                },
              ],
            }),
          ],
          queued_total: 2,
        },
        language,
      );
      const queue = screen.getByRole("region", { name: title });
      const items = within(queue).getAllByRole("listitem", { name: /cosa/ });
      expect(items.map((item) => item.getAttribute("aria-label"))).toEqual([
        "Primera cosa que esperar",
        "Segunda cosa",
      ]);
      expect(within(items[0]!).getByText("Primera cosa que esperar").getAttribute("title")).toBe(
        "Primera cosa que esperar",
      );
      expect(within(items[1]!).getByText("plano-inventado.png")).toBeTruthy();
      expect(screen.getByText(new RegExp(`Deimos .*${line}`))).toBeTruthy();
      fireEvent.click(within(items[1]!).getByRole("button", { name: now }));
      fireEvent.click(within(items[0]!).getByRole("button", { name: remove }));
      expect(sent).toEqual([
        { command: "chat_queued", id: "q-2", action: "send_now" },
        { command: "chat_queued", id: "q-1", action: "remove" },
      ]);
    },
  );

  it.each([
    ["es", "En cola", "2 más esperan en otras conversaciones", "Quitar", "Enviar ya"],
    ["en", "Queued", "2 more are waiting in other conversations", "Remove", "Send now"],
  ] as const)(
    "says in %s how many wait in other conversations, and each can be removed from here",
    (language, title, line, remove, now) => {
      const sent = shown(
        {
          ...working,
          queued: [],
          queued_elsewhere: [
            message("b-1", "Escrito en otra", { session_id: "conversacion-b" }),
            message("c-1", "De una que ya no está", { session_id: "conversacion-c" }),
          ],
          queued_total: 2,
        },
        language,
      );
      const queue = screen.getByRole("region", { name: title });
      expect(within(queue).getByText(line)).toBeTruthy();
      const away = within(queue).getByRole("listitem", { name: "De una que ya no está" });
      expect(within(away).queryByRole("button", { name: now })).toBeNull();
      fireEvent.click(within(away).getByRole("button", { name: remove }));
      expect(sent).toEqual([{ command: "chat_queued", id: "c-1", action: "remove" }]);
    },
  );

  it("one waiting in another conversation is said in the singular", () => {
    shown({
      ...working,
      queued_elsewhere: [message("b-1", "Solo uno", { session_id: "conversacion-b" })],
      queued_total: 1,
    });
    expect(screen.getByText("1 más espera en otra conversación")).toBeTruthy();
  });

  it("with nothing waiting shows no list", () => {
    shown({ ...working, queued_total: 0 });
    expect(screen.queryByRole("region", { name: "En cola" })).toBeNull();
  });

  it("full, «Enviar» says why with the numbers and sends nothing", async () => {
    const sent = shown({
      ...working,
      queued: [message("q-1", "Uno"), message("q-2", "Dos"), message("q-3", "Tres")],
      queued_elsewhere: [message("b-1", "De otra", { session_id: "conversacion-b" })],
      queued_total: 4,
    });
    fireEvent.change(screen.getByLabelText("Mensaje para Deimos"), {
      target: { value: "la quinta" },
    });
    const sendButton = screen.getByRole("button", { name: "Enviar" });
    expect(sendButton).toHaveProperty("disabled", true);
    expect(
      screen.getByText(
        "La cola está llena: 4 de 4 mensajes, 3 en esta conversación y 1 en otras. Envía uno ya o quita alguno.",
      ),
    ).toBeTruthy();
    await act(async () => {
      fireEvent.keyDown(screen.getByLabelText("Mensaje para Deimos"), { key: "Enter" });
      await Promise.resolve();
    });
    expect(sent).toEqual([]);
    expect(screen.queryByText(/Lo que envíes se pondrá en cola/)).toBeNull();
  });

  it.each([
    [
      "session_busy",
      {},
      "No se envió: la conversación tiene otro turno en marcha, quizá desde otro Mac.",
    ],
    [
      "turn_outcome_unknown",
      {},
      "No se envió: no se sabe cómo acabó el turno anterior, porque el corte no llegó a tiempo.",
    ],
    [
      "too_many_waiting_turns",
      { count: "5", max: "4" },
      "No se envió: el hub tendría 5 mensajes esperando en esta conversación y el máximo es 4.",
    ],
  ] as const)("a message the hub refused with %s says why", (code, numbers, said) => {
    shown({
      ...working,
      activity: undefined,
      queued: [
        message("q-1", "Lo que no entró", {
          refused: { code: "assistant_failed", data: { code, ...numbers } },
        }),
        message("q-2", "Lo que espera detrás"),
      ],
      queued_total: 2,
    });
    const refused = screen.getByRole("listitem", { name: "Lo que no entró" });
    expect(refused.getAttribute("data-refused")).toBe("true");
    expect(within(refused).getByRole("status").textContent).toBe(said);
    const behind = screen.getByRole("listitem", { name: "Lo que espera detrás" });
    expect(behind.getAttribute("data-refused")).toBeNull();
  });

  it("a message lost with the link says so in English too", () => {
    shown(
      {
        ...working,
        queued: [
          message("q-1", "Lost on the way", {
            refused: { code: "assistant_turn_lost_by_disconnect" },
          }),
        ],
        queued_total: 1,
      },
      "en",
    );
    expect(screen.getByRole("status").textContent).toBe(
      "Not sent: the connection to your hub was lost as it left.",
    );
  });
});

describe("the turn a queued message follows", () => {
  const said = (id: string, role: "user" | "assistant", text: string): ChatMessage => ({
    id,
    role,
    text,
    at_ms: 1,
    streaming: false,
    voice: null,
    receipts: [],
  });

  it("stays after what the hub holds until the page read again holds it", () => {
    const stored = [said("u-0", "user", "Antes"), said("a-0", "assistant", "Respuesta de antes")];
    const ended = [said("u-1", "user", "Primera"), said("a-1", "assistant", "Respuesta")];
    expect(withEndedTurn(stored, ended).map((message) => message.id)).toEqual([
      "u-0",
      "a-0",
      "u-1",
      "a-1",
    ]);
    const reread = [...stored, ...ended];
    expect(withEndedTurn(reread, ended)).toBe(reread);
    expect(withEndedTurn(stored, [])).toBe(stored);
  });
});
