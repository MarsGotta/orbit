import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { Segmented } from "orbit-ui/design/Segmented";
import { Tabs } from "orbit-ui/design/Tabs";
import { chooseTheme } from "orbit-ui/design/theme";
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

function Choices() {
  const [view, setView] = useState("day");
  const [tab, select] = useState("summary");
  return (
    <>
      <button type="button">Before choices</button>
      <Segmented
        label="Calendar view"
        onChange={setView}
        options={[
          { value: "day", label: "Day" },
          { value: "week", label: "Week" },
          { value: "month", label: "Month" },
        ]}
        value={view}
      />
      <Tabs
        label="Draft"
        onSelect={select}
        selected={tab}
        tabs={[
          { id: "summary", label: "Summary" },
          { id: "actions", label: "Actions" },
        ]}
      >
        <button type="button">{tab === "summary" ? "Rewrite summary" : "Add task"}</button>
      </Tabs>
    </>
  );
}

it.each(["light", "dark"] as const)(
  "keeps one selected radio, moves focus with arrows and preserves the tab-panel order in %s",
  async (theme) => {
    chooseTheme(theme);
    render(<Choices />);
    const group = page.getByRole("radiogroup", { name: "Calendar view" });
    await expect.element(group).toBeInTheDocument();
    expect(group.element().getRootNode()).toBe(
      document.querySelector("ki-segmented-control")?.shadowRoot,
    );
    (page.getByRole("button", { name: "Before choices" }).element() as HTMLElement).focus();
    const day = page.getByRole("radio", { name: "Day", checked: true });
    await userEvent.tab();
    expect(day.element().matches(":focus-visible")).toBe(true);
    const focus = getComputedStyle(day.element());
    expect(focus.outlineStyle).toBe("solid");
    expect(focus.outlineWidth).toBe("2px");
    expect(focus.outlineColor).toBe(theme === "light" ? "rgb(91, 75, 219)" : "rgb(169, 158, 250)");
    await userEvent.keyboard("{ArrowLeft}");
    const month = page.getByRole("radio", { name: "Month", checked: true });
    await expect.element(month).toBeInTheDocument();
    expect(month.element().matches(":focus")).toBe(true);
    await userEvent.keyboard("{ArrowDown}");
    await expect.element(day).toBeInTheDocument();
    await page.getByRole("radio", { name: "Week" }).click();
    await expect
      .element(page.getByRole("radio", { name: "Week", checked: true }))
      .toBeInTheDocument();
    expect(page.getByRole("radio", { checked: true }).elements()).toHaveLength(1);
    // WebKit can leave focus on Day after a pointer click, so exercise Tab
    // from the selected segment just as it would work from the keyboard.
    (page.getByRole("radio", { name: "Week" }).element() as HTMLElement).focus();
    await userEvent.tab();
    const summary = page.getByRole("tab", { name: "Summary", selected: true }).element();
    expect(document.activeElement).toBe(summary);
    await userEvent.keyboard("{ArrowDown}");
    const actions = page.getByRole("tab", { name: "Actions", selected: true }).element();
    expect(document.activeElement).toBe(actions);
    const panel = page.getByRole("tabpanel", { name: "Actions" }).element();
    expect(actions.getAttribute("aria-controls")).toBe(panel.id);
    expect(panel.getAttribute("aria-labelledby")).toBe(actions.id);
    await userEvent.tab();
    expect(document.activeElement).toBe(page.getByRole("button", { name: "Add task" }).element());
  },
);
