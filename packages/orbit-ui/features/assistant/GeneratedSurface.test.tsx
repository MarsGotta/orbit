import { act, fireEvent, render, waitFor } from "@testing-library/react";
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

it("sends a generated action once while its receipt is pending", async () => {
  let finish: (accepted: boolean) => void = () => undefined;
  const send = vi.fn(
    () =>
      new Promise<boolean>((resolve) => {
        finish = resolve;
      }),
  );
  render(<MessageList messages={[answer(button)]} send={send} sessionId="freight-bay" />);
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  const control = await screen.findByText("Open crate");
  const native = await waitFor(() => {
    const element = control.closest("ki-button")?.shadowRoot?.querySelector("button");
    if (!element) throw new Error("Missing generated button");
    return element;
  });
  fireEvent.click(native);
  fireEvent.click(native);
  expect(send).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      command: "chat_ui_action",
      submission_id: expect.stringMatching(/^[\da-f-]{36}$/),
      params: {
        session_id: "freight-bay",
        message_id: "2",
        surface_id: "10000000-0000-4000-8000-000000000001",
        revision: 1,
        action: "open",
        path: "root",
        values: {},
      },
    }),
  );
  expect(region.getAttribute("aria-busy")).toBe("true");
  finish(false);
  await waitFor(() => expect(region.getAttribute("aria-busy")).not.toBe("true"));
});

it("releases a surface after a hub refusal and paints the structured history row", async () => {
  const submitted = answer(button);
  const surfaceId = submitted.ui!.id;
  const send = vi.fn().mockResolvedValue(true);
  const props = { messages: [submitted], sessionId: "freight-bay", send };
  const previous = "10000000-0000-4000-8000-000000000011";
  const view = render(
    <MessageList
      {...props}
      uiActions={{
        [surfaceId]: {
          submission_id: previous,
          state: "pending",
        },
      }}
    />,
  );
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  expect(region.getAttribute("aria-busy")).toBe("true");
  const native = await waitFor(() => {
    const control = region.querySelector("ki-button")?.shadowRoot?.querySelector("button");
    if (!control) throw new Error("Missing generated button");
    return control;
  });
  fireEvent.click(native);
  expect(send).not.toHaveBeenCalled();
  view.rerender(
    <MessageList
      {...props}
      uiActions={{
        [surfaceId]: {
          submission_id: previous,
          state: "refused",
          refusal: { code: "ui_action_revision", numbers: { revision: 1, current_revision: 2 } },
        },
      }}
    />,
  );
  expect(region.hasAttribute("aria-busy")).toBe(false);
  expect(screen.getByRole("alert").textContent).toBe(
    "La interfaz está en la revisión 2. La acción usó la revisión 1.",
  );
  fireEvent.click(native);
  expect(send).toHaveBeenCalledTimes(1);
  const user: ChatMessage = {
    ...submitted,
    id: "3",
    role: "user",
    ui: undefined,
    text: "UI action from the hub",
    ui_action: {
      message_id: "2",
      surface_id: surfaceId,
      revision: 1,
      action: "open",
      path: "root",
      values: { bay: "Four" },
    },
  };
  const id = send.mock.calls[0]?.[0].submission_id;
  await waitFor(() => expect(region.getAttribute("aria-busy")).toBe("true"));
  fireEvent.click(native);
  expect(send).toHaveBeenCalledTimes(1);
  view.rerender(
    <MessageList
      {...props}
      messages={[submitted, user]}
      uiActions={{ [surfaceId]: { submission_id: id, state: "accepted" } }}
    />,
  );
  expect(region.hasAttribute("aria-busy")).toBe(false);
  const row = screen.getByRole("article", { name: "Acción de interfaz" });
  expect(row.textContent).toContain("Elegiste «open»");
  expect(row.textContent).toContain("Four");
  expect(screen.queryByText("UI action from the hub")).toBeNull();
});

it("does not send a gesture held by Kimen while the surface was busy", async () => {
  const submitted = answer(button);
  const surfaceId = submitted.ui!.id;
  const send = vi.fn().mockResolvedValue(true);
  const props = { messages: [submitted], sessionId: "freight-bay", send };
  const view = render(<MessageList {...props} />);
  const region = screen.getByRole("region", { name: "Interfaz del asistente" });
  const native = await waitFor(() => {
    const control = region.querySelector("ki-button")?.shadowRoot?.querySelector("button");
    if (!control) throw new Error("Missing generated button");
    return control;
  });
  vi.useFakeTimers({ toFake: ["performance", "setTimeout", "clearTimeout"] });
  try {
    fireEvent.click(native);
    // Kimen 0.9.0 delivers a burst of 10 and holds the last excess gesture.
    for (let click = 0; click < 10; click += 1) fireEvent.click(native);
    expect(send).toHaveBeenCalledTimes(1);
    view.rerender(
      <MessageList
        {...props}
        uiActions={{
          [surfaceId]: { submission_id: send.mock.calls[0]?.[0].submission_id, state: "accepted" },
        }}
      />,
    );
    expect(region.hasAttribute("aria-busy")).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(send).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});
