import { cleanup, render } from "@testing-library/react";
import { page, userEvent } from "@vitest/browser/context";
import { afterEach, expect, it } from "vitest";
import type { AgentWork } from "orbit-ui/bridge/generated/AgentWork";
import { AgentWorkView } from "orbit-ui/features/assistant/AgentWork";
import { configureCopy } from "orbit-ui/i18n";
import { chooseTheme } from "orbit-ui/design/theme";
import { runBridge } from "./test-overlays-bridge";
import "orbit-ui/design/tokens.css";
import "./styles.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
  configureCopy("system", navigator.languages, "Deimos");
});

it("projects and presses a native disclosure and keeps its closed content out of the bridge", async () => {
  render(
    <details>
      <summary>Consultar resultado</summary>
      <p>Resultado seguro</p>
    </details>,
  );
  expect(runBridge({ command: "read" }).tree_markdown).not.toContain("Resultado seguro");
  expect(runBridge({ command: "read" }).elements).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        ax_role: "AXButton",
        name: "Consultar resultado",
        expanded: false,
      }),
    ]),
  );
  expect(runBridge({ command: "press", role: "button", name: "Consultar resultado" }).ok).toBe(
    true,
  );
  expect(runBridge({ command: "read" }).tree_markdown).toContain("Resultado seguro");
  expect(runBridge({ command: "read" }).elements).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ ax_role: "AXButton", name: "Consultar resultado", expanded: true }),
    ]),
  );
});

const work: AgentWork = {
  turn_id: "turn-1",
  started_at_ms: 0,
  tools: 1,
  subjects: ["Calendario"],
  items: [
    {
      id: "tool",
      kind: "tool",
      phase: "failed",
      label: "Leer calendario",
      subject: "dato interno de la herramienta",
      cause: "Sin permiso de calendario",
      steps: [],
      ...{ input: "argumento privado", output: "resultado privado" },
    },
    {
      id: "plan",
      kind: "plan",
      phase: "progress",
      label: "Organizar la reunión",
      steps: [
        { text: "Mirar la agenda", status: "completed" },
        { text: "Preparar el informe", status: "in_progress" },
      ],
    },
    {
      id: "reasoning",
      kind: "reasoning",
      phase: "completed",
      label: "Comparo dos fechas",
      steps: [],
    },
  ],
};

it.each(["light", "dark"] as const)("discloses only public work details in %s", async (theme) => {
  chooseTheme(theme);
  configureCopy("es", ["es-ES"], "Deimos");
  const { container, rerender } = render(
    <AgentWorkView
      inFlight
      wait="approval"
      work={{
        ...work,
        items: work.items.map((item) =>
          item.id === "tool" ? { ...item, phase: "started" } : item,
        ),
      }}
    />,
  );
  const pending = page.getByText("espera tu permiso", { exact: true });
  // WebKit gives the badge a visible box in the closed details' summary.
  await expect
    .poll(() => pending.elements()[0]?.getBoundingClientRect().width ?? 0)
    .toBeGreaterThan(0);
  await expect.element(page.getByRole("list", { name: "Organizar la reunión" })).toBeVisible();
  await expect.element(page.getByText("Preparar el informe")).toBeVisible();
  rerender(<AgentWorkView inFlight={false} work={{ ...work, ended_at_ms: 46_000 }} />);
  const name = "Usó Calendario · 1 paso · 46 s";
  const summaryText = page.getByText(name, { exact: true });
  await expect
    .poll(() => summaryText.elements()[0]?.getBoundingClientRect().width ?? 0)
    .toBeGreaterThan(0);
  const summary = summaryText.element().closest("summary");
  expect(summary).not.toBeNull();
  const read = () => runBridge({ command: "read" });
  expect(read().elements).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ ax_role: "AXButton", name, expanded: false }),
    ]),
  );
  expect(read().tree_markdown).not.toContain("Sin permiso de calendario");
  summary?.focus();
  expect(getComputedStyle(summary as HTMLElement).outlineWidth).toBe("2px");
  await userEvent.keyboard(" ");
  await expect.element(page.getByText("Sin permiso de calendario", { exact: true })).toBeVisible();
  expect(read().elements).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ ax_role: "AXButton", name, expanded: true }),
    ]),
  );
  expect(read().tree_markdown).not.toContain("Comparo dos fechas");
  expect(runBridge({ command: "press", role: "button", name: "Razonamiento" }).ok).toBe(true);
  await expect.element(page.getByText("Comparo dos fechas", { exact: true })).toBeVisible();
  for (const hidden of [
    "dato interno de la herramienta",
    "argumento privado",
    "resultado privado",
  ]) {
    expect(container.textContent).not.toContain(hidden);
    expect(read().tree_markdown).not.toContain(hidden);
  }
  expect(runBridge({ command: "press", role: "button", name }).ok).toBe(true);
  expect(read().tree_markdown).not.toContain("Comparo dos fechas");
});
