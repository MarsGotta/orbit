import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { afterEach, expect, it, onTestFinished, vi } from "vitest";
import { useState } from "react";
import { Button } from "orbit-ui/design/Button";
import { Dialog } from "orbit-ui/design/Dialog";
import { EditMenu } from "orbit-ui/design/EditMenu";
import { chooseTheme } from "orbit-ui/design/theme";
import "orbit-ui/design/tokens.css";
import { FloatingSection } from "./showcase/sheet/PartSections";
import { runBridge } from "./test-overlays-bridge";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

const palette = { light: "rgb(255, 255, 255)", dark: "rgb(27, 27, 31)" };

function DialogFixture({
  onSubmit,
}: {
  onSubmit: (data: FormData, submitter: HTMLElement | null) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)} type="button">
        Open recording
      </button>
      {open && (
        <Dialog
          footer={
            <Button form="meeting-form" type="submit">
              Record
            </Button>
          }
          onClose={() => setOpen(false)}
          title="New recording"
          subtitle="Choose which audio to record"
        >
          <form
            id="meeting-form"
            onSubmit={(event) => {
              event.preventDefault();
              onSubmit(
                new FormData(event.currentTarget),
                (event.nativeEvent as SubmitEvent).submitter,
              );
            }}
          >
            <input aria-label="Title" name="title" />
            <label>
              <input defaultChecked name="source" type="radio" value="mic" />
              Microphone
            </label>
            <label>
              <input name="source" type="radio" value="system" />
              System audio
            </label>
            <textarea aria-label="Notes" name="notes" />
          </form>
        </Dialog>
      )}
    </>
  );
}

function deferAnimationFrames() {
  const pendingFrames: FrameRequestCallback[] = [];
  const frames = vi.spyOn(window, "requestAnimationFrame");
  frames.mockImplementation((callback) => pendingFrames.push(callback));
  const resume = () => {
    frames.mockRestore();
    for (const callback of pendingFrames.splice(0)) requestAnimationFrame(callback);
  };
  onTestFinished(resume);
  return resume;
}

it.each([
  ["light with a deferred footer render", "light", true],
  ["light", "light", false],
  ["dark", "dark", false],
] as const)(
  "submits through the dialog and restores focus in %s",
  async (_name, theme, deferFooter) => {
    chooseTheme(theme);
    const resumeFrames = deferFooter ? deferAnimationFrames() : undefined;
    const submitted = vi.fn();
    render(<DialogFixture onSubmit={submitted} />);
    const opener = page.getByRole("button", { name: "Open recording" });
    (opener.element() as HTMLElement).focus();
    await userEvent.keyboard("{Enter}");
    // Let the pending footer render finish once Orbit defers entry focus.
    if (resumeFrames && document.activeElement === opener.element()) resumeFrames();
    const dialog = page.getByRole("dialog", { name: "New recording" });
    await expect.element(dialog).toBeVisible();
    expect(dialog.element().matches(":modal")).toBe(true);
    await expect.element(dialog).toHaveAccessibleDescription("Choose which audio to record");
    expect(getComputedStyle(dialog.element()).backgroundColor).toBe(palette[theme]);
    const title = page.getByRole("textbox", { name: "Title" });
    const close = page.getByRole("button", { name: "Close", exact: true });
    const record = page.getByRole("button", { name: "Record", exact: true });
    await expect.element(title).toHaveFocus();
    await userEvent.keyboard("Alder planning{Enter}");
    expect(submitted).toHaveBeenCalledTimes(1);
    expect(submitted.mock.calls[0]?.[0].get("title")).toBe("Alder planning");
    expect(submitted.mock.calls[0]?.[1]).toBe(record.element());

    await userEvent.tab({ shift: true });
    await expect.element(close).toHaveFocus();
    await userEvent.tab({ shift: true });
    await expect.element(record).toHaveFocus();
    resumeFrames?.();
    await userEvent.tab();
    await expect.element(close).toHaveFocus();

    const source = page.getByRole("radio", { name: "System audio" });
    const read = runBridge({ command: "read" });
    expect(read.elements).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ ax_role: "AXRadioButton", name: "System audio", checked: false }),
        expect.objectContaining({ ax_role: "AXButton", name: "Record" }),
      ]),
    );
    expect(runBridge({ command: "press", role: "radio", name: "System audio" }).ok).toBe(true);
    await expect.element(source).toBeChecked();
    expect(runBridge({ command: "press", role: "button", name: "Record" }).ok).toBe(true);
    await record.click();
    expect(submitted).toHaveBeenCalledTimes(3);
    expect(submitted.mock.calls[1]?.[0].get("source")).toBe("system");
    expect(submitted.mock.calls[2]?.[0].get("source")).toBe("system");

    await userEvent.keyboard("{Escape}");
    await expect.poll(() => document.querySelector("ki-dialog")).toBeNull();
    await expect.element(opener).toHaveFocus();

    await userEvent.keyboard("{Enter}");
    await expect.element(dialog).toBeVisible();
    // Native light dismissal is exercised with a real pointer on the backdrop.
    await page
      .getByRole("dialog", { name: "New recording" })
      .click({ position: { x: -8, y: -8 }, force: true });
    await expect.poll(() => document.querySelector("ki-dialog")).toBeNull();
    await expect.element(opener).toHaveFocus();
  },
);

it("keeps Enter inside a multiline edit, and saves once from a one-line field", async () => {
  const save = vi.fn();
  const close = vi.fn();
  function Edit() {
    const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(true)} ref={setAnchor} type="button">
          Edit draft
        </button>
        {open && (
          <EditMenu
            anchor={anchor}
            canSave
            onSave={save}
            onClose={() => {
              close();
              setOpen(false);
            }}
            title="Draft"
            width={400}
          >
            <input aria-label="Name" />
            <textarea aria-label="Description" />
          </EditMenu>
        )}
      </>
    );
  }
  render(<Edit />);
  const trigger = page.getByRole("button", { name: "Edit draft" });
  (trigger.element() as HTMLElement).focus();
  await userEvent.keyboard("{Enter}");
  const name = page.getByRole("textbox", { name: "Name" });
  const description = page.getByRole("textbox", { name: "Description" });
  await expect.element(name).toHaveFocus();
  await userEvent.tab();
  await expect.element(description).toHaveFocus();
  await userEvent.keyboard("First{Enter}Second");
  await expect.element(description).toHaveValue("First\nSecond");
  expect(save).not.toHaveBeenCalled();
  await userEvent.tab({ shift: true });
  await userEvent.keyboard("{Enter}{Escape}");
  expect(save).toHaveBeenCalledOnce();
  expect(close).toHaveBeenCalledOnce();
  await expect.element(trigger).toHaveFocus();
});

it.each(["light", "dark"] as const)("leaves the design sheet usable in %s", async (theme) => {
  chooseTheme(theme);
  render(<FloatingSection />);
  const dialog = page.getByRole("dialog", { name: "Cambiar el título" });
  // Wait for existing custom elements to render before testing the initial state.
  await expect.element(page.getByRole("button", { name: "Abrir nota" })).toBeVisible();
  expect(document.querySelector("ki-dialog")).toBeNull();
  const opener = page.getByRole("button", { name: "Abrir diálogo" });
  (opener.element() as HTMLElement).focus();
  await userEvent.keyboard("{Enter}");
  await expect.element(dialog).toBeVisible();
  await expect.element(page.getByRole("textbox", { name: "Título" })).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  await expect.element(dialog).not.toBeInTheDocument();
  await expect.element(opener).toHaveFocus();
});
