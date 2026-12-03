import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import { chooseTheme } from "orbit-ui/design/theme";
import { AddAssistant } from "orbit-ui/features/assistant/AddAssistant";
import { MessageList } from "orbit-ui/features/assistant/MessageList";
import { assistantSnapshot } from "orbit-ui/features/assistant/test-assistants";
import { configureCopy } from "orbit-ui/i18n";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
  configureCopy("system", navigator.languages, "Deimos");
});

it.each(["light", "dark"] as const)(
  "opens and closes the add-assistant wizard in %s",
  async (theme) => {
    chooseTheme(theme);
    configureCopy("es", ["es-ES"], "Deimos");
    function Wizard() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Nuevo asistente
          </button>
          {open && (
            <AddAssistant
              onClose={() => setOpen(false)}
              send={vi.fn()}
              snapshot={assistantSnapshot()}
            />
          )}
        </>
      );
    }
    render(<Wizard />);
    const opener = page.getByRole("button", { name: "Nuevo asistente" });
    (opener.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    const wizard = page.getByRole("dialog", { name: "Añadir un asistente · paso 1 de 4" });
    const close = page.getByRole("button", { name: "Cerrar", exact: true });
    const next = page.getByRole("button", { name: "Continuar" });
    await expect.element(close).toHaveFocus();
    expect(wizard.element().matches(":modal")).toBe(true);
    await userEvent.tab({ shift: true });
    await expect.element(next).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    await expect
      .element(page.getByRole("dialog", { name: "Añadir un asistente · paso 2 de 4" }))
      .toBeVisible();
    await userEvent.keyboard("{Escape}");
    await expect.element(opener).toHaveFocus();
    await expect.element(page.getByRole("dialog")).not.toBeInTheDocument();
  },
);

it.each(["light", "dark"] as const)(
  "edits an answer by keyboard and restores the opener in %s",
  async (theme) => {
    chooseTheme(theme);
    configureCopy("es", ["es-ES"], "Deimos");
    const send = vi.fn();
    const reply: ChatMessage = {
      id: `cedar-${theme}`,
      role: "assistant",
      text: "Plano del depósito.",
      at_ms: 0,
      streaming: false,
      voice: null,
      receipts: [],
    };
    render(<MessageList messages={[reply]} send={send} />);
    const opener = page.getByRole("button", { name: "Editar y copiar" });
    (opener.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    const editor = page.getByRole("dialog", { name: "Editar la respuesta" });
    const body = page.getByRole("textbox", { name: "Texto de la respuesta" });
    await expect.element(editor).toBeVisible();
    expect(editor.element().matches(":modal")).toBe(true);
    await expect.element(body).toHaveFocus();
    await userEvent.keyboard(" Norte");
    await expect.element(body).toHaveTextContent("Plano del depósito. Norte");
    await userEvent.keyboard("{Escape}");
    await expect.element(opener).toHaveFocus();
    await expect.element(editor).not.toBeInTheDocument();
    expect(send).not.toHaveBeenCalled();
  },
);
