import { cleanup, render, screen } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import { chooseTheme } from "orbit-ui/design/theme";
import { configureCopy } from "orbit-ui/i18n";
import "orbit-ui/design/tokens.css";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  chooseTheme("system");
});

const answer = {
  id: "2",
  role: "assistant",
  text: "Choose a depot bay.",
  at_ms: 0,
  streaming: false,
  voice: null,
  receipts: [],
  ui: {
    id: "10000000-0000-4000-8000-000000000001",
    catalog_version: "1.12.0",
    revision: 1,
    fallback: "Choose a depot bay.",
    spec: {
      version: 1,
      actions: ["choose", "confirm"],
      root: {
        component: "ki-card",
        slots: {
          "": [
            {
              component: "ki-select",
              id: "bay",
              action: "choose",
              collect: { bay: "bay" },
              props: { label: "Depot bay", value: "north", required: true },
              slots: {
                "": [
                  {
                    component: "ki-option",
                    props: { value: "north" },
                    slots: { "": ["North bay"] },
                  },
                  {
                    component: "ki-option",
                    props: { value: "south" },
                    slots: { "": ["South bay"] },
                  },
                  {
                    component: "ki-option",
                    props: { value: "closed", disabled: true },
                    slots: { "": ["Closed bay"] },
                  },
                  { component: "ki-option", props: { value: "" }, slots: { "": ["Unassigned"] } },
                ],
              },
            },
            {
              component: "ki-button",
              action: "confirm",
              collect: { bay: "bay" },
              slots: { "": ["Confirm bay"] },
            },
          ],
        },
      },
    },
  },
} satisfies ChatMessage;

async function renderWithoutAnchoring() {
  const supports = CSS.supports.bind(CSS);
  vi.spyOn(CSS, "supports").mockImplementation((property: string, value?: string) =>
    property === "position-area"
      ? false
      : value === undefined
        ? supports(property)
        : supports(property, value),
  );
  const { MessageList } = await import("orbit-ui/features/assistant/MessageList");
  const { Select } = await import("orbit-ui/design/Select");
  configureCopy("en", ["en"], "Cedar");
  const send = vi.fn().mockResolvedValue(true);
  const props = { messages: [answer], send, sessionId: "depot" };
  const app = (submissionId?: string) => (
    <>
      <Select
        label="Orbit choice"
        options={[{ value: "a", label: "A" }]}
        value="a"
        onChange={vi.fn()}
      />
      <MessageList
        {...props}
        uiActions={
          submissionId === undefined
            ? undefined
            : {
                [answer.ui.id]: { submission_id: submissionId, state: "accepted" },
              }
        }
      />
    </>
  );
  return { view: render(app()), app, send };
}

it.each(["light", "dark"] as const)(
  "uses native options and sends the same actions without CSS anchor positioning in %s",
  async (theme) => {
    chooseTheme(theme);
    const { view, app, send } = await renderWithoutAnchoring();
    const region = screen.getByRole("region", { name: "Assistant interface" });
    await expect.poll(() => region.querySelector("select")?.value).toBe("north");
    expect(region.querySelector("ki-select")).toBeNull();
    expect(customElements.get("ki-select")).toBeUndefined();
    const select = screen.getByRole<HTMLSelectElement>("combobox", { name: "Depot bay" });
    expect(
      Array.from(select.options, ({ value, text, disabled }) => [value, text, disabled]),
    ).toEqual([
      ["north", "North bay", false],
      ["south", "South bay", false],
      ["closed", "Closed bay", true],
      ["", "Unassigned", false],
    ]);
    const control = page.getByRole("combobox", { name: "Depot bay" });
    const button = page.getByRole("button", { name: "Confirm bay" });
    // The catalog mounts the field before the card renders its default slot.
    await expect.element(control).toBeVisible();
    await expect.element(button).toBeVisible();
    region.focus();
    await userEvent.keyboard("{Tab}");
    expect(document.activeElement).toBe(select);
    await control.selectOptions("");
    expect(select.validity.valueMissing || select.validity.customError).toBe(true);
    (button.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    expect(send).not.toHaveBeenCalled();
    await expect.element(control).toHaveFocus();
    await control.selectOptions("south");
    await expect
      .poll(() => send.mock.calls[0]?.[0]?.params)
      .toMatchObject({
        action: "choose",
        node_id: "bay",
        values: { bay: "south" },
      });
    await button.click();
    expect(send).toHaveBeenCalledTimes(1);
    view.rerender(app(send.mock.calls[0]?.[0]?.submission_id));
    await button.click();
    await expect
      .poll(() => send.mock.calls[1]?.[0]?.params)
      .toMatchObject({
        action: "confirm",
        path: "root.slots.[1]",
        values: { bay: "south" },
      });
  },
);
