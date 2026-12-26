import { cleanup, render, screen } from "@testing-library/react";
import { commands, userEvent } from "vitest/browser";
import type {} from "@vitest/browser-playwright";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import { chooseTheme } from "orbit-ui/design/theme";
import { MessageList } from "orbit-ui/features/assistant/MessageList";
import { configureCopy } from "orbit-ui/i18n";
import "orbit-ui/design/tokens.css";
import "orbit-ui/design/kimen-theme.css";
import { waitForInventoryPaint } from "./generated-surface-test-helpers";

declare module "vitest/browser" {
  interface BrowserCommands {
    reduceMotion: (enabled: boolean) => Promise<void>;
  }
}

afterEach(async () => {
  cleanup();
  chooseTheme("system");
  await commands.reduceMotion(false);
});

function surface(spec: unknown, fallback: string): ChatMessage {
  return {
    id: "2",
    role: "assistant",
    text: fallback,
    at_ms: 0,
    streaming: false,
    voice: null,
    receipts: [],
    ui: {
      id: "10000000-0000-4000-8000-000000000001",
      catalog_version: "1.12.0",
      revision: 1,
      fallback,
      spec,
    },
  };
}

const inventory = {
  version: 1,
  actions: ["open"],
  root: {
    component: "ki-card",
    slots: {
      header: ["Bay inventory"],
      "": [
        {
          component: "ki-list",
          slots: {
            "": Array.from({ length: 16 }, (_, index) => ({
              component: "ki-list-item",
              slots: { "": [index === 0 ? "Bay four" : `Crate ${index}`] },
            })),
          },
        },
        { component: "ki-stat", props: { label: "Crates", value: 12 } },
      ],
      footer: [
        {
          component: "ki-button",
          props: { variant: "primary" },
          slots: { "": ["Open crate"] },
          action: "open",
        },
        { component: "ki-button", slots: { "": ["Close crate"] } },
      ],
    },
  },
};

it.for([
  ["light", "rgb(91, 75, 219)", false],
  ["dark", "rgb(107, 91, 224)", true],
] as const)(
  "paints the inventory and lets controls take focus in %s",
  async ([theme, accent, reduced], { onTestFinished }) => {
    await commands.reduceMotion(reduced);
    chooseTheme(theme);
    configureCopy("en", ["en"], "Cedar");
    const answer = surface(inventory, "Bay four is open.");
    const send = vi.fn();
    const paint = new AbortController();
    onTestFinished(() => paint.abort());
    const report: NonNullable<React.ComponentProps<typeof MessageList>["report"]> = async (
      issue,
    ) => {
      paint.abort(new Error(`Inventory render failed: ${issue.data?.cause ?? issue.code}`));
    };
    render(
      <div style={{ width: "260px" }}>
        <MessageList messages={[answer]} send={send} report={report} />
      </div>,
    );
    const region = screen.getByRole("region", { name: "Assistant interface" });
    await waitForInventoryPaint(region, paint.signal);
    expect(region.querySelector("ki-list-item")?.textContent).toBe("Bay four");
    expect(region.querySelector("ki-stat")?.shadowRoot?.textContent).toContain("12");
    const first = region.querySelector("ki-button");
    const button = first?.shadowRoot?.querySelector("button");
    if (!button) throw new Error("Missing the first inventory button");
    expect(getComputedStyle(button).backgroundColor).toBe(accent);
    await userEvent.click(region, { position: { x: 2, y: 2 } });
    button.focus();
    expect(first?.shadowRoot?.activeElement).toBe(button);
    await userEvent.keyboard("{Enter}{Tab}");
    const second = region.querySelectorAll("ki-button")[1];
    expect(second?.shadowRoot?.activeElement).toBe(second?.shadowRoot?.querySelector("button"));
    expect(send).not.toHaveBeenCalled();
    expect(getComputedStyle(region).overflowX).toBe("auto");
    expect(region.getBoundingClientRect().width).toBeLessThanOrEqual(260);
    expect(region.scrollHeight).toBeGreaterThan(region.clientHeight);
    if (reduced) {
      expect(matchMedia("(prefers-reduced-motion: reduce)").matches).toBe(true);
      for (const host of region.querySelectorAll("*")) {
        if (host.shadowRoot) expect(host.shadowRoot.getAnimations()).toHaveLength(0);
      }
    }
  },
);

it("paints both stepper glyphs in a generated number input", async () => {
  const answer = surface(
    {
      version: 1,
      root: { component: "ki-number-input", props: { label: "Crates", steppers: true } },
    },
    "Set the crate count.",
  );
  const view = render(<MessageList messages={[answer]} send={vi.fn()} />);
  const number = () => view.container.querySelector("ki-number-input")?.shadowRoot;
  // Since Kimen 0.10 the stepper glyphs are inline SVG, not ki-icon.
  await expect.poll(() => number()?.querySelectorAll("button svg").length).toBe(2);
  for (const [part, strokes] of [
    ["decrease", 1],
    ["increase", 2],
  ] as const) {
    const svg = () => number()?.querySelector(`[part="${part}"] svg`);
    await expect.poll(() => svg()?.querySelectorAll("path").length ?? 0).toBe(strokes);
    expect(svg()?.getBoundingClientRect().width ?? 0).toBeGreaterThan(0);
  }
});

it("keeps the open select anchored or closes it when the chat scrolls", async () => {
  const answer = surface(
    {
      version: 1,
      root: {
        component: "ki-select",
        props: { label: "Depot bay" },
        slots: {
          "": [{ component: "ki-option", props: { value: "four" }, slots: { "": ["Bay four"] } }],
        },
      },
    },
    "Choose a depot bay.",
  );
  const report = vi.fn().mockResolvedValue(undefined);
  const view = render(
    <div style={{ height: 220, overflow: "auto", width: 280 }} data-testid="chat-scroll">
      <div style={{ height: 80 }} />
      <MessageList messages={[answer]} send={vi.fn()} report={report} />
      <div style={{ height: 360 }} />
    </div>,
  );
  const scroller = screen.getByTestId("chat-scroll");
  const select = () => view.container.querySelector("ki-select");
  const trigger = () => select()?.shadowRoot?.querySelector<HTMLButtonElement>('[role="combobox"]');
  await expect.poll(() => report.mock.calls[0]?.[0]?.data?.cause ?? Boolean(trigger())).toBe(true);
  await userEvent.click(scroller, { position: { x: 2, y: 2 } });
  trigger()?.focus();
  await userEvent.keyboard("{ArrowDown}");
  await expect.poll(() => trigger()?.getAttribute("aria-expanded")).toBe("true");
  const listbox = select()?.shadowRoot?.querySelector('[role="listbox"]');
  const button = trigger();
  if (!listbox || !button) throw new Error("Missing the generated combobox or listbox");
  expect(listbox?.getBoundingClientRect().height).toBeGreaterThan(0);
  const before = selectPosition(button, listbox);
  scroller.scrollTop = 48;
  await expect.poll(() => before.triggerTop - button.getBoundingClientRect().top).toBe(48);
  await expect
    .poll(() => {
      if (button.getAttribute("aria-expanded") === "false") return { outcome: "closed" };
      const after = selectPosition(button, listbox);
      const outcome = Math.abs(after.gap - before.gap) <= 1 ? "anchored" : "detached";
      return { outcome, before, after };
    })
    .toMatchObject({ outcome: expect.stringMatching(/^(anchored|closed)$/) });
  if (button.getAttribute("aria-expanded") === "false") await userEvent.keyboard("{ArrowDown}");
  await expect.poll(() => button.getAttribute("aria-expanded")).toBe("true");
  await userEvent.keyboard("{Enter}");
  // Distinguish stale ARIA from a popover that stayed open or a choice that did not commit.
  await expect
    .poll(() => [trigger()?.ariaExpanded, listbox.matches(":popover-open"), select()?.value])
    .toEqual(["false", false, "four"]);
  // Kimen settles the value at once and paints the trigger's text in the next animation frame,
  // which a loaded WebKit can hold for longer than a poll waits. Kimen asked for its frame
  // first and callbacks run in order: after this one the text is there, or it was never coming.
  await new Promise((resolve) => requestAnimationFrame(resolve));
  expect(trigger()?.textContent).toContain("Bay four");
});

function selectPosition(button: Element, listbox: Element) {
  const trigger = button.getBoundingClientRect();
  const popup = listbox.getBoundingClientRect();
  const gap = Math.min(Math.abs(popup.bottom - trigger.top), Math.abs(popup.top - trigger.bottom));
  return { triggerTop: trigger.top, popupTop: popup.top, gap };
}
