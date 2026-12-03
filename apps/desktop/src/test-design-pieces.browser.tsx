import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AssistantAvatar } from "orbit-ui/design/AssistantAvatar";
import { Card } from "orbit-ui/design/Card";
import { Icon } from "orbit-ui/design/Icon";
import { ProgressCard } from "orbit-ui/design/ProgressCard";
import { RadioList } from "orbit-ui/design/RadioList";
import { Tooltip } from "orbit-ui/design/Tooltip";
import { chooseTheme } from "orbit-ui/design/theme";
import { runBridge } from "./test-overlays-bridge";
import "orbit-ui/design/tokens.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

const sources = [
  { value: "system", label: "System audio", help: "Includes the microphone" },
  { value: "mic", label: "Microphone only" },
] as const;

function Sources({ onChange }: { onChange: (value: string) => void }) {
  const [value, setValue] = useState<"system" | "mic">("system");
  return (
    <RadioList
      label="Recording source"
      name="source"
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
      options={sources}
      value={value}
    />
  );
}

it.each(["light", "dark"] as const)(
  "chooses one recording source with arrows and AX in %s",
  async (theme) => {
    chooseTheme(theme);
    const changed = vi.fn();
    render(
      <>
        <button type="button">Before choices</button>
        <Sources onChange={changed} />
        <button type="button">After choices</button>
      </>,
    );
    const group = page.getByRole("radiogroup", { name: "Recording source" });
    await expect.element(group).toBeVisible();
    const system = page.getByRole("radio", { name: "System audio Includes the microphone" });
    const mic = page.getByRole("radio", { name: "Microphone only" });
    await expect.element(system).toBeChecked();
    const before = page.getByRole("button", { name: "Before choices" });
    (before.element() as HTMLElement).focus();
    await userEvent.tab();
    expect(system.element().getRootNode()).toHaveProperty("activeElement", system.element());
    await userEvent.keyboard("{ArrowDown}");
    expect(mic.element().getRootNode()).toHaveProperty("activeElement", mic.element());
    await expect.element(mic).toBeChecked();
    await expect.element(system).not.toBeChecked();
    expect(changed.mock.calls).toEqual([["mic"]]);
    await userEvent.tab();
    await expect.element(page.getByRole("button", { name: "After choices" })).toHaveFocus();

    expect(runBridge({ command: "read" }).elements).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          ax_role: "AXRadioButton",
          name: "System audio Includes the microphone",
          checked: false,
        }),
        expect.objectContaining({
          ax_role: "AXRadioButton",
          name: "Microphone only",
          checked: true,
        }),
      ]),
    );
    expect(
      runBridge({ command: "press", role: "radio", name: "System audio Includes the microphone" })
        .ok,
    ).toBe(true);
    await expect.element(system).toBeChecked();
    await expect.element(mic).not.toBeChecked();
    expect(changed.mock.calls).toEqual([["mic"], ["system"]]);
  },
);

it.each(["light", "dark"] as const)(
  "paints the avatar and measured progress without extra announcements in %s",
  async (theme) => {
    chooseTheme(theme);
    const sizes = [18, 20, 26, 28, 36, 40, 56] as const;
    const { container } = render(
      <Card>
        <h2>Cedar</h2>
        {sizes.map((size) => (
          <AssistantAvatar color={3} key={size} name="𝒞edar" size={size} />
        ))}
        <Icon name="plus" size={15} title="Add" />
        <ProgressCard percent={38} remaining="Three minutes">
          Transcribing
        </ProgressCard>
      </Card>,
    );
    await expect.element(page.getByRole("heading", { name: "Cedar" })).toBeVisible();
    expect(page.getByRole("region", { name: "Cedar" }).query()).toBeNull();
    const avatars = Array.from(container.querySelectorAll("ki-avatar"));
    expect(avatars).toHaveLength(7);
    for (const [index, avatar] of avatars.entries()) {
      const part = () => avatar.shadowRoot?.querySelector('[part="avatar"]');
      await expect.poll(() => part()?.textContent).toBe("𝒞");
      expect(part() && getComputedStyle(part()!).width).toBe(`${sizes[index]}px`);
      expect(part() && getComputedStyle(part()!).height).toBe(`${sizes[index]}px`);
      expect(getComputedStyle(avatar).backgroundColor).toBe(
        getComputedStyle(avatar).getPropertyValue("--o-c3s").trim(),
      );
      expect(avatar.getAttribute("aria-hidden")).toBe("true");
    }
    const glyph = page.getByRole("img", { name: "Add" });
    await expect.element(glyph).toBeVisible();
    expect(glyph.element().getBoundingClientRect().width).toBe(15);
    await expect
      .poll(() => glyph.element().shadowRoot?.querySelectorAll("svg path").length)
      .toBe(2);

    const status = page.getByRole("status");
    await expect.element(status).toHaveTextContent("TranscribingThree minutes");
    expect(page.getByRole("progressbar").query()).toBeNull();
    const progress = status.element().querySelector("[data-progress]");
    await expect
      .poll(() => {
        const track = progress?.shadowRoot
          ?.querySelector('[part="track"]')
          ?.getBoundingClientRect();
        const indicator = progress?.shadowRoot
          ?.querySelector('[part="indicator"]')
          ?.getBoundingClientRect();
        return track && indicator ? (indicator.right - track.left) / track.width : 0;
      })
      .toBeCloseTo(0.38, 2);
  },
);

it.each(["light", "dark"] as const)(
  "keeps the menu tooltip silent and hides it on open in %s",
  async (theme) => {
    chooseTheme(theme);
    function MenuButton() {
      const [expanded, setExpanded] = useState(false);
      return (
        <Tooltip text="Recording options">
          <button
            aria-expanded={expanded}
            aria-label="Options"
            onClick={() => setExpanded(true)}
            type="button"
          >
            …
          </button>
        </Tooltip>
      );
    }
    render(
      <>
        <button type="button">Previous</button>
        <MenuButton />
      </>,
    );
    const button = page.getByRole("button", { name: "Options" });
    const hint = page.getByText("Recording options");
    await button.hover();
    await expect.element(hint).toBeVisible();
    await expect.element(hint).toHaveAttribute("aria-hidden", "true");
    await expect.element(button).not.toHaveAttribute("aria-description");
    const previous = page.getByRole("button", { name: "Previous" });
    await previous.hover();
    (previous.element() as HTMLElement).focus();
    await expect.element(hint).not.toBeInTheDocument();
    await userEvent.tab();
    await expect.element(hint).toBeVisible();
    await userEvent.keyboard("{Enter}");
    await expect.element(button).toHaveAttribute("aria-expanded", "true");
    await expect.element(hint).not.toBeInTheDocument();
  },
);
