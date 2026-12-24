import { shadowScreen, shadowWithin } from "../../test-shadow-screen";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AssistantFoldersSnapshot } from "../../bridge/generated/AssistantFoldersSnapshot";
import type { FolderView } from "../../bridge/generated/FolderView";
import { CopyProvider } from "../../i18n/CopyProvider";
import { AssistantFolders } from "./AssistantFolders";

afterEach(cleanup);

// Invented folders of an invented person.
const NUBARIA: FolderView = {
  id: "f1",
  path: "/Users/ana/Proyectos/Nubaria",
  access: { state: "accessible" },
  level: "read",
};

function show(language: "es" | "en", folders: FolderView[], send = vi.fn()) {
  const snapshot: AssistantFoldersSnapshot = { state: "known", max: 8, folders };
  render(
    <CopyProvider choice={language}>
      <AssistantFolders daemonReady folders={snapshot} privacyStopped={false} send={send} />
    </CopyProvider>,
  );
  return send;
}

async function levels(name: string) {
  const group = await shadowScreen.findByRole("radiogroup", { name });
  return shadowWithin((group.getRootNode() as ShadowRoot).host as HTMLElement);
}

it.each([
  ["es", "Qué pueden hacer en Nubaria", "Solo leer", "Leer y cambiar", "Disponible"],
  ["en", "What they can do in Nubaria", "Read only", "Read and change", "Available"],
] as const)(
  "%s: a new folder is at read only, and raising and lowering send its level",
  async (language, label, read, change, available) => {
    const send = show(language, [NUBARIA]);
    const choices = await levels(label);
    await waitFor(() =>
      expect(choices.getByRole("radio", { name: read }).getAttribute("aria-checked")).toBe("true"),
    );
    expect(screen.getByText(available)).toBeTruthy();
    act(() => choices.getByRole("radio", { name: change }).click());
    expect(send).toHaveBeenLastCalledWith({
      command: "assistant_folder_set_level",
      id: "f1",
      level: "change",
    });
    cleanup();
    const lower = show(language, [{ ...NUBARIA, level: "change" }]);
    const raised = await levels(label);
    act(() => raised.getByRole("radio", { name: read }).click());
    expect(lower).toHaveBeenLastCalledWith({
      command: "assistant_folder_set_level",
      id: "f1",
      level: "read",
    });
  },
);

it("while macOS renews the permission the row says so and takes no other change", async () => {
  const send = show("es", [{ ...NUBARIA, level_state: { state: "renewing" } }]);
  const choices = await levels("Qué pueden hacer en Nubaria");
  const said = screen.getByText("Pidiendo a macOS el permiso para cambiarla…");
  expect(said.getAttribute("aria-live")).toBe("polite");
  act(() => choices.getByRole("radio", { name: "Leer y cambiar" }).click());
  act(() => choices.getByRole("radio", { name: "Solo leer" }).click());
  expect(send).not.toHaveBeenCalled();
});

it.each([
  [
    { kind: "folder_unavailable", cause: { kind: "bookmark_unresolvable", domain: "D", code: 4 } },
    "No se encuentra: se borró o su disco no está conectado. Vuelve a añadir la carpeta.",
  ],
  [{ kind: "timeout", waited_ms: 20_000, deadline_ms: 20_000 }, "macOS no contestó en 20 s"],
  [{ kind: "helper_not_running" }, "el ayudante de Orbit no está en marcha"],
] as const)("a refused change of level is said in its row with its cause", (refusal, text) => {
  show("es", [{ ...NUBARIA, level_state: { state: "refused", refusal } }]);
  const said = screen.getByText((content) => content.includes(text));
  expect(said.getAttribute("aria-live")).toBe("polite");
  expect(said.closest("[data-busy]")).toBeNull();
});

it("saved levels that could not be read leave the folder at read only and say why", async () => {
  show("en", [
    {
      ...NUBARIA,
      level_state: {
        state: "stored_unreadable",
        cause: "storage payload has an invalid structure",
      },
    },
  ]);
  const choices = await levels("What they can do in Nubaria");
  await waitFor(() =>
    expect(choices.getByRole("radio", { name: "Read only" }).getAttribute("aria-checked")).toBe(
      "true",
    ),
  );
  expect(
    screen.getByText(
      "Couldn’t read its saved level: it counts as “Read only”. (storage payload has an invalid structure)",
    ),
  ).toBeTruthy();
});
