import { clickRadio } from "./test-radio";
import { shadowScreen } from "../test-shadow-screen";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { Field } from "./Field";
import { RadioList } from "./RadioList";
import { Segmented } from "./Segmented";
import { Tabs } from "./Tabs";

afterEach(cleanup);

const views = [
  { value: "day", label: "Día" },
  { value: "week", label: "Semana" },
  { value: "month", label: "Mes" },
];

function View({ onChange }: { onChange: (value: string) => void }) {
  const [value, setValue] = useState("week");
  return (
    <Segmented
      label="Vista"
      onChange={(next) => {
        onChange(next);
        setValue(next);
      }}
      options={views}
      value={value}
    />
  );
}

it("the segmented control is a radio group the arrows move through", async () => {
  const change = vi.fn();
  render(<View onChange={change} />);
  expect(await shadowScreen.findByRole("radiogroup", { name: "Vista" })).toBeTruthy();
  const week = await shadowScreen.findByRole("radio", { name: "Semana" });
  await waitFor(() => expect(week.getAttribute("aria-checked")).toBe("true"));
  expect(week.tabIndex).toBe(0);
  fireEvent.click(week);
  expect(change).toHaveBeenCalledExactlyOnceWith("week");
  expect((await shadowScreen.findByRole("radio", { name: "Día" })).tabIndex).toBe(-1);
  fireEvent.keyDown(week, { key: "ArrowRight" });
  const month = await shadowScreen.findByRole("radio", { name: "Mes", checked: true });
  expect(month.getAttribute("aria-checked")).toBe("true");
  expect((month.getRootNode() as ShadowRoot).activeElement).toBe(month);
  fireEvent.keyDown(month, { key: "ArrowRight" });
  expect(await shadowScreen.findByRole("radio", { name: "Día", checked: true })).toBeTruthy();
  fireEvent.click(week);
  await waitFor(() => expect(week.getAttribute("aria-checked")).toBe("true"));
});

function Sections() {
  const [tab, setTab] = useState("summary");
  return (
    <Tabs
      label="Nota"
      onSelect={setTab}
      selected={tab}
      tabs={[
        { id: "summary", label: "Resumen" },
        { id: "actions", label: "Acciones · 3" },
      ]}
    >
      {tab === "summary" ? "El resumen" : "Las acciones"}
    </Tabs>
  );
}

it("tabs mark the chosen one, move with the arrows and label their panel", () => {
  render(<Sections />);
  const summary = screen.getByRole("tab", { name: "Resumen" });
  expect(summary.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("tabpanel", { name: "Resumen" }).textContent).toBe("El resumen");
  fireEvent.keyDown(summary, { key: "ArrowRight" });
  const actions = screen.getByRole("tab", { name: "Acciones · 3" });
  expect(actions.getAttribute("aria-selected")).toBe("true");
  expect(document.activeElement).toBe(actions);
  expect(screen.getByRole("tabpanel", { name: "Acciones · 3" }).textContent).toBe("Las acciones");
});

it("the radio list is real radios, each with its help", async () => {
  function Audio() {
    const [value, setValue] = useState("system");
    return (
      <RadioList
        label="Qué audio grabar"
        name="audio"
        onChange={setValue}
        options={[
          {
            value: "system",
            label: "Audio del sistema",
            help: "Lo que suena en el Mac y tu micrófono",
          },
          { value: "mic", label: "Solo mi micrófono", help: "Para una reunión en persona" },
        ]}
        value={value}
      />
    );
  }
  render(<Audio />);
  expect(await shadowScreen.findByRole("radiogroup", { name: "Qué audio grabar" })).toBeTruthy();
  const mic = await shadowScreen.findByRole<HTMLInputElement>("radio", {
    name: "Solo mi micrófono Para una reunión en persona",
  });
  expect(mic).toBeInstanceOf(HTMLInputElement);
  clickRadio(mic);
  expect(mic.checked).toBe(true);
});

it("a field is labelled above, helped below, and says «✓ Guardado» once saved", () => {
  render(<Field help="Así te saluda Orbit cada mañana." label="Tu nombre" saved />);
  const input = screen.getByLabelText("Tu nombre");
  expect(input.getAttribute("aria-describedby")).toBeTruthy();
  const help = document.getElementById(input.getAttribute("aria-describedby") ?? "");
  expect(help?.textContent).toBe("Así te saluda Orbit cada mañana.");
  expect(screen.getByText("✓ Guardado")).toBeTruthy();
});
