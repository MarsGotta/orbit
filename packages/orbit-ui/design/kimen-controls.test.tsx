import { KiButton } from "@kimen/react/ki-button";
import { KiInput } from "@kimen/react/ki-input";
import { KiSwitch } from "@kimen/react/ki-switch";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { shadowScreen as screen } from "../test-setup";
import type { ButtonProps } from "./Button";
import type { FieldProps } from "./Field";
import type { SwitchProps } from "./Switch";

// Prototypes of the Orbit primitives, local to these tests until KIM-5.
function Button({ children, onClick }: Pick<ButtonProps, "children"> & { onClick: () => void }) {
  return <KiButton onClick={onClick}>{children}</KiButton>;
}

function Switch({ checked, label, onCheckedChange }: SwitchProps) {
  return (
    <KiSwitch
      aria-label={label}
      checked={checked}
      onChange={(event) => void onCheckedChange(event.currentTarget.checked)}
    />
  );
}

function Field({
  label,
  value,
  onValueChange,
}: Pick<FieldProps, "label"> & {
  value: string;
  onValueChange: (value: string) => void;
}) {
  return (
    <KiInput
      label={label}
      value={value}
      onInput={(event) => onValueChange(event.currentTarget.value)}
    />
  );
}

it("presses the button by the name of its slotted text", async () => {
  const save = vi.fn();
  render(
    <>
      <Button onClick={save}>Save draft</Button>
      <div hidden>
        <Button onClick={save}>Save draft</Button>
      </div>
    </>,
  );
  await userEvent.setup().click(await screen.findByRole("button", { name: "Save draft" }));
  expect(save).toHaveBeenCalledOnce();
});

it("toggles the named switch and reports both checked states to React", async () => {
  const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const change = vi.fn();
  function Settings() {
    const [checked, setChecked] = useState(false);
    return (
      <>
        <Switch
          checked={checked}
          label="Keep draft"
          onCheckedChange={(next) => {
            change(next);
            setChecked(next);
          }}
        />
        <output>{checked ? "Draft kept" : "Draft discarded"}</output>
      </>
    );
  }
  render(<Settings />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("switch", { name: "Keep draft", checked: false }));
  expect(screen.getByRole("switch", { name: "Keep draft", checked: true })).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe("Draft kept");
  await user.click(screen.getByRole("switch", { name: "Keep draft", checked: true }));
  expect(screen.getByRole("switch", { name: "Keep draft", checked: false })).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe("Draft discarded");
  expect(change.mock.calls).toEqual([[true], [false]]);
  expect(errors).not.toHaveBeenCalled();
});

it("types in the named field and reports the value to React", async () => {
  const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
  function Draft() {
    const [title, setTitle] = useState("");
    return (
      <>
        <Field label="Draft title" value={title} onValueChange={setTitle} />
        <output>{title}</output>
      </>
    );
  }
  const { container } = render(<Draft />);
  const field = await screen.findByRole<HTMLInputElement>("textbox", { name: "Draft title" });
  expect(screen.getByText("Draft title").tagName).toBe("LABEL");
  await userEvent.setup().type(field, "Weekly draft");
  expect(field.value).toBe("Weekly draft");
  expect(container.querySelector("ki-input")?.value).toBe("Weekly draft");
  expect(screen.getByRole("status").textContent).toBe("Weekly draft");
  expect(errors).not.toHaveBeenCalled();
});
