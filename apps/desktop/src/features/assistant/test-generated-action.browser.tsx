import { cleanup, render } from "@testing-library/react";
import { userEvent } from "vitest/browser";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import { MessageList } from "orbit-ui/features/assistant/MessageList";
import { configureCopy } from "orbit-ui/i18n";
import "orbit-ui/design/tokens.css";
import "orbit-ui/design/kimen-theme.css";
import { paintReport, waitForSurfacePaint } from "./generated-surface-test-helpers";

afterEach(cleanup);

const answer: ChatMessage = {
  id: "2",
  role: "assistant",
  text: "Choose a freight bay.",
  at_ms: 0,
  streaming: false,
  voice: null,
  receipts: [],
  ui: {
    id: "10000000-0000-4000-8000-000000000001",
    catalog_version: "1.12.0",
    revision: 1,
    fallback: "Choose a freight bay.",
    spec: {
      version: 1,
      actions: ["open", "confirm"],
      root: {
        component: "ki-card",
        slots: {
          "": [
            { component: "ki-button", id: "open", action: "open", slots: { "": ["Open crate"] } },
            { component: "ki-input", id: "bay", props: { label: "Freight bay", required: true } },
            {
              component: "ki-button",
              props: { variant: "primary" },
              action: "confirm",
              collect: { bay: "bay" },
              slots: { "": ["Confirm bay"] },
            },
          ],
        },
      },
    },
  },
};

it("sends a generated button and the live fields of a small generated form", async ({
  onTestFinished,
}) => {
  configureCopy("en", ["en"], "Cedar");
  const send = vi.fn().mockResolvedValue(true);
  const paint = new AbortController();
  onTestFinished(() => paint.abort());
  const report = paintReport(paint);
  const props = { messages: [answer], send, sessionId: "freight-bay", report };
  const view = render(<MessageList {...props} />);
  const button = (index: number) =>
    view.container.querySelectorAll("ki-button")[index]?.shadowRoot?.querySelector("button");
  const input = () => view.container.querySelector("ki-input")?.shadowRoot?.querySelector("input");
  await waitForSurfacePaint(view.container, paint.signal, () =>
    Boolean(button(0) && button(1) && input()),
  );
  await userEvent.click(button(0)!);
  await expect.poll(() => send.mock.calls.length).toBe(1);
  expect(send.mock.calls[0]?.[0]).toMatchObject({ params: { action: "open", node_id: "open" } });
  expect(send.mock.calls[0]?.[0]?.params.values).toEqual({});
  await userEvent.click(button(1)!);
  expect(send).toHaveBeenCalledTimes(1);
  view.rerender(
    <MessageList
      {...props}
      uiActions={{
        [answer.ui!.id]: {
          submission_id: send.mock.calls[0]?.[0].submission_id,
          state: "accepted",
        },
      }}
    />,
  );
  await userEvent.click(button(1)!);
  expect(send).toHaveBeenCalledTimes(1);
  await userEvent.fill(input()!, "Bay four");
  await userEvent.click(button(1)!);
  await expect.poll(() => send.mock.calls.length).toBe(2);
  expect(send.mock.calls[1]?.[0]).toMatchObject({
    params: { action: "confirm", path: "root.slots.[2]" },
  });
  expect(send.mock.calls[1]?.[0]?.params.values).toEqual({ bay: "Bay four" });
});
