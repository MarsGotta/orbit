import { fireEvent, render, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import { shadowScreen as screen } from "../../test-setup";
import { MessageList } from "./MessageList";

const button = {
  version: 1,
  root: { component: "ki-button", slots: { "": ["Open crate"] }, action: "open" },
  actions: ["open"],
};
const fallback = "The crate is ready.";

function answer(spec?: unknown): ChatMessage {
  const message: ChatMessage = {
    id: "2",
    role: "assistant",
    text: `The inventory is ready.\n\n${fallback}`,
    at_ms: 0,
    streaming: false,
    voice: null,
    receipts: [],
  };
  return spec === undefined
    ? message
    : Object.assign(message, {
        ui: {
          id: "10000000-0000-4000-8000-000000000001",
          catalog_version: "1.12.0",
          revision: 1,
          spec,
          fallback,
        },
      });
}

it("renders an allowlisted surface under the answer and keeps its action local", async () => {
  const send = vi.fn();
  render(<MessageList messages={[answer(button)]} send={send} />);
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  expect(screen.getByText("The inventory is ready.")).toBeTruthy();
  const control = await screen.findByText("Open crate");
  expect(region.contains(control)).toBe(true);
  expect(screen.queryByText(fallback)).toBeNull();
  const native = await waitFor(() => {
    const element = control.closest("ki-button")?.shadowRoot?.querySelector("button");
    if (!element) throw new Error("The generated button has not upgraded");
    return element;
  });
  fireEvent.click(native);
  expect(send).not.toHaveBeenCalled();
});

it.each([
  ["unlisted_component", { version: 1, root: { component: "div" } }],
  ["excluded_property", { ...button, root: { ...button.root, props: { command: "show-modal" } } }],
  [
    "catalog_validation",
    { ...button, root: { ...button.root, props: { variant: "private-mark" } } },
  ],
])("shows the plain fallback and reports the closed cause %s", async (cause, spec) => {
  const report = vi.fn().mockResolvedValue(undefined);
  const reporting = { report };
  render(<MessageList messages={[answer(spec)]} send={vi.fn()} {...reporting} />);
  await waitFor(() =>
    expect(report).toHaveBeenCalledExactlyOnceWith({
      op: expect.any(String),
      class: "failed",
      source: "ui",
      code: "chat_ui_render_failed",
      data: { cause },
    }),
  );
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  expect(region.textContent).toBe(fallback);
  expect(screen.getByText("The inventory is ready.")).toBeTruthy();
  expect(region.querySelector("ki-button")).toBeNull();
});

it("rejects a registered internal icon as an authored tag", async () => {
  const report = vi.fn().mockResolvedValue(undefined);
  const spec = { version: 1, root: { component: "ki-icon", props: { name: "plus" } } };
  render(<MessageList messages={[answer(spec)]} send={vi.fn()} report={report} />);
  await waitFor(() =>
    expect(report).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        code: "chat_ui_render_failed",
        data: { cause: "unlisted_component" },
      }),
    ),
  );
  expect(customElements.get("ki-icon")).toBeDefined();
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  expect(region.textContent).toBe(fallback);
  expect(region.querySelector("ki-icon")).toBeNull();
});

it("keeps the existing answer when history omits ui", () => {
  render(<MessageList messages={[answer()]} send={vi.fn()} />);
  expect(screen.getByText(fallback)).toBeTruthy();
  expect(screen.queryByRole("region", { name: "Interfaz del asistente" })).toBeNull();
});
