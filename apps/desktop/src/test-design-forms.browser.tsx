import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { Field } from "orbit-ui/design/Field";
import { TextInput } from "orbit-ui/design/TextInput";
import { chooseTheme } from "orbit-ui/design/theme";
import { createRef, useState, type RefObject } from "react";
import { afterEach, expect, it, vi } from "vitest";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

function DraftForm({
  input,
  onInput,
  onSubmit,
}: {
  input: RefObject<HTMLInputElement | null>;
  onInput: (value: string) => void;
  onSubmit: (value: FormDataEntryValue | null, submitter: HTMLElement | null) => void;
}) {
  const [value, setValue] = useState("");
  const [saved, setSaved] = useState(false);
  return (
    <>
      <button type="button">Before form</button>
      <form
        id="fixture"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit(
            new FormData(event.currentTarget).get("draft"),
            (event.nativeEvent as SubmitEvent).submitter,
          );
          setSaved(true);
        }}
      >
        <Field
          autoComplete="organization"
          help="The team that owns the draft"
          label="Draft"
          name="draft"
          onChange={(event) => setValue(event.currentTarget.value)}
          onInput={(event) => onInput(event.currentTarget.value)}
          ref={input}
          saved={saved}
          value={value}
        />
        <TextInput aria-label="Filter" />
      </form>
      <button disabled={!value} form="fixture" type="submit">
        Save draft
      </button>
    </>
  );
}

it.each(["light", "dark"] as const)(
  "submits controlled text by Enter with the native input ref, events and external submitter in %s",
  async (theme) => {
    chooseTheme(theme);
    const input = createRef<HTMLInputElement>();
    const submitted = vi.fn();
    const inputEvent = vi.fn();
    render(<DraftForm input={input} onInput={inputEvent} onSubmit={submitted} />);
    const draft = page.getByRole("textbox", { name: "Draft" });
    expect(draft.element()).toBe(input.current);
    expect(draft.element().getAttribute("autocomplete")).toBe("organization");
    await expect.element(draft).toHaveAccessibleDescription("The team that owns the draft");
    (page.getByRole("button", { name: "Before form" }).element() as HTMLElement).focus();
    await userEvent.tab();
    expect(document.activeElement).toBe(input.current);
    await userEvent.keyboard("{Enter}");
    expect(submitted).not.toHaveBeenCalled();
    await userEvent.keyboard("Northwind");
    expect(inputEvent).toHaveBeenLastCalledWith("Northwind");
    expect(input.current?.value).toBe("Northwind");
    await userEvent.keyboard("{Enter}");
    expect(submitted).toHaveBeenCalledExactlyOnceWith(
      "Northwind",
      page.getByRole("button", { name: "Save draft" }).element(),
    );
    expect(page.getByText("✓ Saved", { exact: true }).element().getAttribute("aria-live")).toBe(
      "polite",
    );
    await userEvent.tab();
    const filter = page.getByRole("textbox", { name: "Filter" }).element();
    expect(document.activeElement).toBe(filter);
    expect(getComputedStyle(filter).outlineWidth).toBe("2px");
  },
);
