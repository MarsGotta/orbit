import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { afterEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { NewSkill } from "orbit-ui/features/assistant/agents/NewSkill";
import { Popover } from "orbit-ui/design/Popover";
import { Toast, ToastStack } from "orbit-ui/design/Toast";
import { chooseTheme } from "orbit-ui/design/theme";
import "orbit-ui/design/tokens.css";
import { runBridge } from "./test-overlays-bridge";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

const palette = { light: "rgb(255, 255, 255)", dark: "rgb(27, 27, 31)" };

it.each(["light", "dark"] as const)(
  "keeps an anchored form reachable above a clipped toolbar in %s",
  async (theme) => {
    chooseTheme(theme);
    function Toolbar() {
      const [open, setOpen] = useState(false);
      return (
        <div style={{ height: 48, overflow: "hidden" }}>
          <Popover label="Filter notes" onOpenChange={setOpen} open={open} trigger="Filters">
            <input aria-label="Topic" />
          </Popover>
        </div>
      );
    }
    render(<Toolbar />);
    const trigger = page.getByRole("button", { name: "Filters" });
    (trigger.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    const field = page.getByRole("textbox", { name: "Topic" });
    await expect.element(field).toHaveFocus();
    const surface = page.getByRole("dialog", { name: "Filter notes" }).element();
    expect(getComputedStyle(surface).backgroundColor).toBe(palette[theme]);
    const element = field.element();
    const { x, y, width, height } = element.getBoundingClientRect();
    const hit = document.elementFromPoint(x + width / 2, y + height / 2);
    expect([element, element.closest("ki-popover")]).toContain(hit);
    await userEvent.keyboard("{Escape}");
    await expect.element(trigger).toHaveAttribute("aria-expanded", "false");
    await expect.element(trigger).toHaveFocus();
  },
);

it.each(["light", "dark"] as const)(
  "opens and operates two skill commands by keyboard in %s",
  async (theme) => {
    chooseTheme(theme);
    const create = vi.fn();
    render(<NewSkill busy={false} maxBytes={4096} onCause={vi.fn()} onOpen={create} />);
    // The default copy follows the browser. The menu items' order is the same in both languages.
    const trigger = page.getByRole("button", { name: /New skill|Nueva habilidad/i });
    await expect.element(trigger).toHaveAttribute("aria-haspopup", "menu");
    (trigger.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    const items = page.getByRole("menuitem");
    await expect.poll(() => items.nth(0).element().matches(":focus")).toBe(true);
    await userEvent.keyboard("{ArrowDown}");
    await expect.poll(() => items.nth(1).element().matches(":focus")).toBe(true);
    const read = runBridge({ command: "read" });
    const commands = read.elements?.filter(({ role }) => role === "menuitem");
    expect(commands?.map(({ ax_role }) => ax_role)).toEqual(["AXMenuItem", "AXMenuItem"]);
    expect(read.tree_markdown?.match(/\[\d+\] AXMenuItem/g)).toHaveLength(2);
    await userEvent.keyboard("{Escape}");
    await expect.element(trigger).toHaveFocus();
    expect(create).not.toHaveBeenCalled();
    await userEvent.keyboard("{Enter}{Enter}");
    expect(create).toHaveBeenCalledOnce();
    await userEvent.keyboard("{Enter}");
    expect(runBridge({ command: "press", role: "menuitem", name: commands?.[0]?.name }).ok).toBe(
      true,
    );
    expect(create).toHaveBeenCalledTimes(2);
  },
);

it.each(["light", "dark"] as const)(
  "exposes the notice signal, role and text through the bridge in %s",
  async (theme) => {
    chooseTheme(theme);
    const undo = vi.fn();
    render(
      <>
        <ToastStack />
        <Toast message="Recording discarded" onClose={vi.fn()} onUndo={undo} />
        <Toast kind="failed" message="Alder notes could not be saved" onClose={vi.fn()} />
      </>,
    );
    await expect.element(page.getByRole("alert")).toBeVisible();
    await expect.element(page.getByRole("status")).toBeVisible();
    const stack = document.querySelector("ki-toaster")?.shadowRoot?.querySelector('[part="stack"]');
    expect(stack && getComputedStyle(stack).position).toBe("fixed");
    const toast = document.querySelector("ki-toast")?.shadowRoot?.querySelector('[part="toast"]');
    expect(toast && getComputedStyle(toast).backgroundColor).toBe(palette[theme]);
    expect(document.querySelector("ki-toaster [data-signal='failed']")).toBeTruthy();
    expect(runBridge({ command: "read" }).tree_markdown).toContain("Recording discarded");
    const button = page.getByRole("button", { name: /^Undo|^Deshacer/ });
    (button.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    expect(undo).toHaveBeenCalledOnce();
    expect(document.querySelector("ki-toaster [data-signal='done']")).toBeNull();
    await expect.element(page.getByRole("alert")).toBeVisible();
  },
);

it("keeps a controlled popover open when the caller declines dismissal", async () => {
  const request = vi.fn();
  render(
    <Popover label="Filter notes" onOpenChange={request} open trigger="Filters">
      <input aria-label="Topic" />
    </Popover>,
  );
  const field = page.getByRole("textbox", { name: "Topic" });
  await expect.element(field).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  expect(request).toHaveBeenCalledExactlyOnceWith(false);
  await expect.element(page.getByRole("dialog", { name: "Filter notes" })).toBeVisible();
  await expect
    .element(page.getByRole("button", { name: "Filters" }))
    .toHaveAttribute("aria-expanded", "true");
});
