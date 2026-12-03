import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { afterEach, expect, it, vi } from "vitest";
import { installClipboard } from "orbit-ui/bridge/clipboard";
import { configureCopy } from "orbit-ui/i18n";
import { chooseTheme } from "orbit-ui/design/theme";
import { MessageList } from "orbit-ui/features/assistant/MessageList";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import { runBridge } from "./test-overlays-bridge";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
  configureCopy("system", navigator.languages, "Deimos");
});

const question: ChatMessage = {
  id: "turn-1",
  role: "user",
  text: "¿Dónde está el informe?",
  at_ms: 0,
  streaming: false,
  voice: null,
  receipts: [],
};

const answer: ChatMessage = {
  ...question,
  id: "answer",
  role: "assistant",
  text: "Aquí tienes el informe.",
  attachments: [
    {
      id: "report",
      name: "informe.pdf",
      mime: "application/pdf",
      kind: "pdf",
      bytes: 42,
      pages: 2,
    },
  ],
};

vi.mock("orbit-ui/bridge/attachments", () => ({
  copyImage: vi.fn(),
  openAttachment: vi.fn(),
  attachmentBytes: () => Promise.resolve(new Uint8Array([37, 80, 68, 70]).buffer),
}));

function deferNativeClose(dialog: Element) {
  let deferred = false;
  const defer = (event: Event) => {
    event.stopImmediatePropagation();
    deferred = true;
  };
  dialog.addEventListener("close", defer, { capture: true, once: true });
  return () => {
    dialog.removeEventListener("close", defer, true);
    if (deferred) dialog.dispatchEvent(new Event("close"));
  };
}

it.each(["light", "dark"] as const)(
  "opens a generated PDF from the answer in %s",
  async (theme) => {
    chooseTheme(theme);
    configureCopy("es", ["es-ES"], "Deimos");
    render(<MessageList messages={[question, answer]} send={() => undefined} />);
    const opener = page.getByRole("button", { name: "Ver informe.pdf" });
    await expect.element(opener).toBeVisible();
    await expect.element(opener.getByText("2 páginas · 42 B")).toBeVisible();
    expect(opener.element().querySelector("ki-file-card")).not.toBeNull();
    (opener.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    const viewer = page.getByRole("dialog", { name: "informe.pdf" });
    await expect.element(viewer).toBeVisible();
    expect(viewer.element().matches(":modal")).toBe(true);
    await expect.element(page.getByRole("button", { name: "Abrir", exact: true })).toHaveFocus();
    // The native dialog can disappear before Kimen reports the close.
    const resumeClose = deferNativeClose(viewer.element());
    try {
      await userEvent.keyboard("{Escape}");
      await expect.element(viewer).not.toBeInTheDocument();
      await expect.element(opener).toHaveFocus();
      expect(runBridge({ command: "press", role: "button", name: "Ver informe.pdf" }).ok).toBe(
        true,
      );
      await expect.element(viewer).toBeVisible();
    } finally {
      resumeClose();
    }
  },
);

it.each(["light", "dark"] as const)(
  "keeps code readable, selectable and copyable in %s",
  async (theme) => {
    chooseTheme(theme);
    configureCopy("es", ["es-ES"], "Deimos");
    const copyText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    installClipboard({ copyText });
    const source = 'const chosen = "<b>literal</b>";';
    const reply = {
      ...answer,
      attachments: [],
      text: `\`\`\`ts
${source}
\`\`\``,
    };
    const { container, rerender } = render(
      <MessageList messages={[{ ...reply, streaming: true }]} send={() => undefined} />,
    );
    const code = page.getByRole("region", { name: "TypeScript" });
    await expect.element(code).toHaveTextContent(source);
    expect(code.element().querySelector(".syntax-keyword")).toBeNull();
    rerender(<MessageList messages={[reply]} send={() => undefined} />);
    await expect
      .poll(() => code.element().querySelector(".syntax-keyword")?.textContent)
      .toBe("const");
    expect(code.element().querySelector("b")).toBeNull();
    const copy = page.getByRole("button", { name: "Copiar código" });
    (copy.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    expect(copyText).toHaveBeenLastCalledWith(source);
    await expect.element(page.getByRole("button", { name: "Copiado" })).toBeVisible();
    expect(runBridge({ command: "press", role: "button", name: "Copiado" }).ok).toBe(true);
    expect(copyText).toHaveBeenCalledTimes(2);

    const text = code.element().querySelector(".line-text")?.childNodes[1];
    const selection = window.getSelection();
    if (!text || !selection) throw new Error("Missing code text or selection");
    selection.setBaseAndExtent(text, 1, text, 7);
    expect(selection.toString()).toBe("chosen");
    text.parentElement?.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, composed: true }));
    await expect.element(page.getByRole("button", { name: "Responder a esto" })).toBeVisible();
    expect(container.querySelector("ki-code-block")).not.toBeNull();
    selection.removeAllRanges();
  },
);
