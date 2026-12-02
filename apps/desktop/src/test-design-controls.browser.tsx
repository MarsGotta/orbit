import { act, cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { Button } from "orbit-ui/design/Button";
import { Checkbox } from "orbit-ui/design/Checkbox";
import { IconButton } from "orbit-ui/design/IconButton";
import { Switch } from "orbit-ui/design/Switch";
import { chooseTheme } from "orbit-ui/design/theme";
import "orbit-ui/design/tokens.css";
import noteStyles from "orbit-ui/features/notes/Note.module.css";
import { createRef, useState, type ComponentRef, type Ref } from "react";
import { afterEach, expect, it, vi } from "vitest";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

async function tabTo(control: Element, color: string, ring = control) {
  await userEvent.tab();
  expect(control.matches(":focus-visible")).toBe(true);
  const style = getComputedStyle(ring);
  expect(style.outlineStyle).toBe("solid");
  expect(style.outlineWidth).toBe("2px");
  expect(style.outlineColor).toBe(color);
}

function ToggleFixtures({
  checkbox,
  toggle,
  disabled,
}: {
  checkbox: Ref<ComponentRef<typeof Checkbox>>;
  toggle: Ref<ComponentRef<typeof Switch>>;
  disabled: boolean;
}) {
  const [filed, file] = useState(false);
  const [kept, keep] = useState(false);
  return (
    <>
      <div className={noteStyles.actionRow}>
        <Checkbox checked={filed} disabled={disabled} onCheckedChange={file} ref={checkbox}>
          <span className={noteStyles.actionText}>File draft</span>
        </Checkbox>
      </div>
      <Switch
        checked={kept}
        disabled={disabled}
        label="Keep draft"
        onCheckedChange={keep}
        ref={toggle}
      />
    </>
  );
}

function assertTaskFont(root: ShadowRoot) {
  const label = root.querySelector('[part="label"]')!;
  const style = getComputedStyle(label);
  expect(style.fontSize).toBe("14px");
  expect(style.lineHeight).toBe("21px");
}

async function assertDisabledToggle(role: "checkbox" | "switch", name: string) {
  const locator = page.getByRole(role, { name, checked: false });
  await expect.element(locator).toBeInTheDocument();
  const control = locator.element() as HTMLInputElement;
  await expect.poll(() => control.disabled).toBe(true);
  act(() => control.click());
  expect(locator.element()).toBe(control);
}

const palettes = [
  { theme: "light", focus: "rgb(91, 75, 219)" },
  { theme: "dark", focus: "rgb(169, 158, 250)" },
] as const;

it.each(palettes)(
  "tabs through all four controls in $theme and activates each twice",
  async ({ theme, focus }) => {
    chooseTheme(theme);
    const save = vi.fn();
    const copy = vi.fn();
    const start = createRef<HTMLInputElement>();
    const checkbox = createRef<ComponentRef<typeof Checkbox>>();
    const toggle = createRef<ComponentRef<typeof Switch>>();
    const fixture = (disabled: boolean) => (
      <>
        <input ref={start} aria-label="Keyboard starting point" />
        <Button onClick={save}>Save draft</Button>
        <IconButton aria-label="Copy draft" icon="copy" label="Copy" onClick={copy} size={28} />
        <ToggleFixtures checkbox={checkbox} disabled={disabled} toggle={toggle} />
      </>
    );
    const view = render(fixture(false));
    expect(getComputedStyle(document.documentElement).colorScheme).toBe(theme);
    act(() => start.current?.focus());
    for (const [name, action] of [
      ["Save draft", save],
      ["Copy draft", copy],
    ] as const) {
      const control = page.getByRole("button", { name }).element();
      await tabTo(control, focus);
      if (name === "Copy draft")
        expect(document.querySelector("[data-tooltip]")?.textContent).toBe("Copy");
      await userEvent.keyboard(" ");
      expect(action).toHaveBeenCalledOnce();
      await userEvent.keyboard("{Enter}");
      expect(action).toHaveBeenCalledTimes(2);
    }
    const toggles = [
      ["checkbox", "File draft", "control", checkbox],
      ["switch", "Keep draft", "track", toggle],
    ] as const;
    for (const [role, name, part, ref] of toggles) {
      const locator = page.getByRole(role, { name });
      await expect.element(locator).toBeInTheDocument();
      const control = locator.element() as HTMLInputElement;
      const host = document.querySelector(`ki-${role}`);
      expect(ref.current).toBe(host);
      expect(host?.shadowRoot).toBe(control.getRootNode());
      if (role === "checkbox") assertTaskFont(host!.shadowRoot!);
      const ring = host!.shadowRoot!.querySelector(`[part="${part}"]`);
      expect(ring).not.toBeNull();
      await tabTo(control, focus, ring!);
      await userEvent.keyboard(" ");
      expect(page.getByRole(role, { name, checked: true }).element()).toBe(control);
      await userEvent.keyboard("{Enter}");
      expect(page.getByRole(role, { name, checked: false }).element()).toBe(control);
      act(() => {
        control.blur();
        ref.current?.focus();
      });
      expect(ref.current?.shadowRoot?.activeElement).toBe(control);
    }
    view.rerender(fixture(true));
    for (const [role, name] of toggles) await assertDisabledToggle(role, name);
  },
);

it.each(palettes)(
  "keeps the save button's width through its three states in $theme",
  ({ theme }) => {
    chooseTheme(theme);
    const labels = { pendingLabel: "Writing the draft", doneLabel: "Draft saved" };
    const view = render(
      <Button feedback="idle" {...labels}>
        Save
      </Button>,
    );
    const button = page.getByRole("button", { name: "Save" }).element();
    const width = button.getBoundingClientRect().width;
    expect(width).toBeGreaterThan(0);
    view.rerender(
      <Button feedback="pending" {...labels}>
        Save
      </Button>,
    );
    const pending = page.getByRole("button", { name: "Writing the draft" }).element();
    expect(pending).toBe(button);
    expect(pending.getAttribute("aria-busy")).toBe("true");
    expect(pending.getBoundingClientRect().width).toBe(width);
    view.rerender(
      <Button feedback="done" {...labels}>
        Save
      </Button>,
    );
    expect(page.getByRole("button", { name: "Draft saved" }).element()).toBe(button);
    expect(button.getBoundingClientRect().width).toBe(width);
  },
);

it("submits both kinds of button with the native ref and submitter after the click handler", () => {
  const save = createRef<HTMLButtonElement>();
  const copy = createRef<HTMLButtonElement>();
  const events: (string | HTMLElement | null)[] = [];
  render(
    <form
      onSubmit={(event) => {
        event.preventDefault();
        events.push((event.nativeEvent as SubmitEvent).submitter);
      }}
    >
      <Button onClick={() => events.push("save")} ref={save} type="submit">
        Save draft
      </Button>
      <IconButton
        icon="copy"
        label="Copy draft"
        onClick={() => events.push("copy")}
        ref={copy}
        size={28}
        type="submit"
      />
    </form>,
  );
  act(() => {
    save.current?.click();
    copy.current?.click();
  });
  expect(save.current).toBe(page.getByRole("button", { name: "Save draft" }).element());
  expect(copy.current).toBe(page.getByRole("button", { name: "Copy draft" }).element());
  expect(events).toEqual(["save", save.current, "copy", copy.current]);
});
