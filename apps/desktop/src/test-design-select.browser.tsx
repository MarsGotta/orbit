import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "vitest/browser";
import { Popover } from "orbit-ui/design/Popover";
import { Select } from "orbit-ui/design/Select";
import { chooseTheme } from "orbit-ui/design/theme";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

const options = [
  { value: "", label: "Hub model" },
  { value: "local", label: "Local model" },
  { value: "remote", label: "Remote model" },
];

function ModelChoice({ focus }: { focus?: (trigger: HTMLElement | null) => void }) {
  const [value, choose] = useState("");
  return (
    <Select
      label="Model"
      labelHidden
      onChange={choose}
      options={options}
      ref={focus}
      value={value}
    />
  );
}

it.each(["light", "dark"] as const)(
  "selects a named option by keyboard, retains the empty option, and anchors the list in %s",
  async (theme) => {
    chooseTheme(theme);
    const change = vi.fn();
    render(
      <>
        <button type="button">Before choices</button>
        <div style={{ width: "220px", margin: "70px 90px" }}>
          <ModelChoice />
          <Select disabled label="Disabled" onChange={change} options={options} value="local" />
        </div>
        <button type="button">After choices</button>
      </>,
    );
    const field = page.getByRole("combobox", { name: "Model" });
    await expect.element(field).toHaveTextContent("Hub model");
    (page.getByRole("button", { name: "Before choices" }).element() as HTMLElement).focus();
    await userEvent.tab();
    expect(field.element().matches(":focus-visible")).toBe(true);
    const focus = getComputedStyle(field.element());
    expect(focus.outlineStyle).toBe("solid");
    expect(focus.outlineWidth).toBe("2px");
    expect(focus.outlineColor).toBe(theme === "light" ? "rgb(91, 75, 219)" : "rgb(169, 158, 250)");
    await userEvent.keyboard(" ");
    const list = page.getByRole("listbox", { name: "Model" });
    await expect.element(list).toBeVisible();
    const listbox = list.element();
    await expect.poll(() => anchorOffset(listbox, field.element())).toBe(0);
    await expect
      .element(page.getByRole("option", { name: "Hub model", selected: true }))
      .toBeVisible();
    await userEvent.keyboard("{ArrowDown}{Enter}");
    await expect.element(field).toHaveTextContent("Local model");
    await expect.element(field).toHaveAttribute("aria-expanded", "false");
    expect(listbox.hasAttribute("hidden")).toBe(true);
    await field.click();
    await page.getByRole("option", { name: "Hub model" }).click();
    await expect.element(field).toHaveTextContent("Hub model");
    await userEvent.tab();
    expect(document.activeElement).toBe(
      page.getByRole("button", { name: "After choices" }).element(),
    );
    const disabled = page
      .getByRole("combobox", { name: "Disabled" })
      .element() as HTMLButtonElement;
    expect(disabled.disabled).toBe(true);
    disabled.click();
    expect(change).not.toHaveBeenCalled();
  },
);

it("uses the first Escape for the open list and lets the surrounding popover handle the second", async () => {
  const escapeOuter = vi.fn();
  render(
    <div
      onKeyDown={(event) => {
        if (event.key === "Escape") escapeOuter();
      }}
    >
      <ModelChoice />
    </div>,
  );
  const field = page.getByRole("combobox", { name: "Model" });
  await expect.element(field).toHaveTextContent("Hub model");
  (field.element() as HTMLElement).focus();
  await userEvent.keyboard("{Enter}{Escape}");
  await expect.element(field).toHaveAttribute("aria-expanded", "false");
  expect(escapeOuter).not.toHaveBeenCalled();
  await userEvent.keyboard("{Escape}");
  expect(escapeOuter).toHaveBeenCalledOnce();
});

it("focuses the first choice when the note options open from the keyboard", async () => {
  const focus = (trigger: HTMLElement | null) => trigger?.focus();
  function NoteOptions() {
    const [open, setOpen] = useState(false);
    return (
      <Popover label="Note options" onOpenChange={setOpen} open={open} trigger="Note options">
        <ModelChoice focus={focus} />
        <button type="button">Apply</button>
      </Popover>
    );
  }
  render(<NoteOptions />);
  (page.getByRole("button", { name: "Note options" }).element() as HTMLElement).focus();
  await userEvent.keyboard("{Enter}");
  const select = page.getByRole("combobox", { name: "Model" });
  await expect.element(select).toHaveTextContent("Hub model");
  expect(select.element().matches(":focus")).toBe(true);
  await userEvent.keyboard("{Enter}");
  await expect.element(page.getByRole("listbox", { name: "Model" })).toBeVisible();
  await userEvent.keyboard("{Escape}");
  await expect.element(select).toHaveAttribute("aria-expanded", "false");
  await expect.element(page.getByRole("dialog", { name: "Note options" })).toBeVisible();
  await userEvent.keyboard("{Escape}");
  const trigger = page.getByRole("button", { name: "Note options" });
  await expect.element(trigger).toHaveAttribute("aria-expanded", "false");
  await expect.element(trigger).toHaveFocus();
});

it("keeps a native named select on WebKit without CSS anchor positioning", async () => {
  const support = vi.spyOn(CSS, "supports").mockReturnValue(false);
  try {
    const change = vi.fn();
    render(<Select label="Model" labelHidden onChange={change} options={options} value="local" />);
    const field = page.getByRole("combobox", { name: "Model" });
    await expect.element(field).toBeInTheDocument();
    expect(field.element().tagName).toBe("SELECT");
    expect((field.element() as HTMLSelectElement).value).toBe("local");
  } finally {
    support.mockRestore();
  }
});

/** The list's inline offset from its trigger, both at rest. */
function anchorOffset(listbox: Element, trigger: Element): number {
  // Finish the list's entrance scale and, since Kimen 0.14, the trigger's
  // pressed dip, so exact equality measures the CSS anchor.
  for (const element of [listbox, trigger]) {
    for (const animation of element.getAnimations()) {
      if (animation instanceof CSSTransition && animation.transitionProperty === "transform") {
        animation.finish();
      }
    }
  }
  return listbox.getBoundingClientRect().left - trigger.getBoundingClientRect().left;
}
