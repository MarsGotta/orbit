import { shadowScreen } from "orbit-ui/test-shadow-screen";
import { selectOptions } from "orbit-ui/design/Select.test-utils";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AgentPort } from "orbit-ui/shared/agent/agent-port";
import { AISettings } from "orbit-ui/features/settings/AISettings";
import { useAISettings } from "orbit-ui/shared/ai-settings/use-ai-settings";
import { AIStep } from "../onboarding/OnboardingAIStep";

afterEach(() => {
  cleanup();
  window.location.hash = "";
});
const settings = {
  providers: [
    {
      id: "hub",
      name: "En tu hub",
      kind: "hub",
      base_url: null,
      key_configured: false,
      models: [{ id: "whisper", capabilities: ["transcription", "word_timestamps"] }],
    },
  ],
  functions: [
    {
      id: "meeting_transcription",
      provider_id: "hub",
      model: "whisper",
      capability: "word_timestamps",
      privacy: "El audio se queda en tu hub.",
    },
  ],
};
const port = () =>
  vi.fn(async (call) => ({ call, outcome: { outcome: "ai_settings", settings } })) as AgentPort;

it("shows function privacy and submits a provider without keeping its key", async () => {
  const agent = port();
  render(<AISettings agent={agent} />);
  expect(await screen.findByText("El audio se queda en tu hub.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Añadir un proveedor" }));
  fireEvent.change(screen.getByLabelText("Nombre del proveedor"), { target: { value: "Cedro" } });
  fireEvent.change(screen.getByLabelText("URL base"), {
    target: { value: "http://127.0.0.1:8080/v1" },
  });
  fireEvent.change(screen.getByLabelText("Clave (opcional)"), {
    target: { value: "invented-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Comprobar y guardar" }));
  expect(await screen.findByText("Guardado en el hub")).toBeTruthy();
  expect(agent).toHaveBeenLastCalledWith(
    expect.objectContaining({
      call: "ai_provider_save",
      provider: expect.objectContaining({ name: "Cedro", api_key: "invented-key" }),
    }),
  );
  expect(screen.queryByDisplayValue("invented-key")).toBeNull();
});

it("onboarding only reads the hub, without adding anything, and opens the same provider form", async () => {
  const agent = port();
  function OnboardingStep() {
    return <AIStep agents={[]} onPair={vi.fn()} paired view={useAISettings(agent)} />;
  }
  render(<OnboardingStep />);
  expect(await screen.findByText("El audio se queda en tu hub.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Un servidor tuyo" }));
  expect(screen.getByLabelText("Nombre del proveedor")).toBeTruthy();
  expect(agent).toHaveBeenCalledExactlyOnceWith({ call: "ai_settings" });
});

it("keeps a provider refusal at its form, clears the key and offers a retry", async () => {
  const agent = vi.fn(async (call) => ({
    call,
    outcome:
      call.call === "ai_settings"
        ? { outcome: "ai_settings", settings }
        : {
            outcome: "refused",
            refusal: {
              code: "ai_key_invalid",
              status: 502,
              message: "El proveedor rechazó la clave",
              numbers: { provider_status: 401 },
            },
          },
  })) as AgentPort;
  render(<AISettings agent={agent} />);
  await screen.findByText("El audio se queda en tu hub.");
  fireEvent.click(screen.getByRole("button", { name: "Añadir un proveedor" }));
  fireEvent.change(screen.getByLabelText("Nombre del proveedor"), { target: { value: "Cedro" } });
  fireEvent.change(screen.getByLabelText("URL base"), {
    target: { value: "http://127.0.0.1:8080/v1" },
  });
  fireEvent.change(screen.getByLabelText("Clave (opcional)"), {
    target: { value: "synthetic-bad-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Comprobar y guardar" }));
  expect((await screen.findByRole("alert")).textContent).toContain("El proveedor rechazó la clave");
  expect(screen.queryByDisplayValue("synthetic-bad-key")).toBeNull();
  expect(screen.getByRole("button", { name: "Comprobar y guardar" })).toBeTruthy();
  expect(screen.queryByText("Guardado en el hub")).toBeNull();
});

it("shows the hub's off-hub privacy line in the function row", async () => {
  const privacy = "El audio sale a Microsoft a través de OpenRouter.";
  const agent = vi.fn(async (call) => ({
    call,
    outcome: {
      outcome: "ai_settings",
      settings: { ...settings, functions: [{ ...settings.functions[0], privacy }] },
    },
  })) as AgentPort;
  render(<AISettings agent={agent} />);
  expect(await screen.findByText(privacy)).toBeTruthy();
});

it("the Notes settings deep link focuses the vault model function", async () => {
  window.location.hash = "#/settings/ia?function=vault";
  const agent = vi.fn<AgentPort>(async (call) => ({
    call,
    outcome: {
      outcome: "ai_settings",
      settings: { ...settings, functions: [{ ...settings.functions[0]!, id: "vault" }] },
    },
  }));
  render(<AISettings agent={agent} />);
  const model = await shadowScreen.findByRole("combobox", {
    name: "Pasar lo importante a Notas",
  });
  await waitFor(() => expect((model.getRootNode() as ShadowRoot).activeElement).toBe(model));
});

it("names the hub's transcriber by the hub, not by its wire id", async () => {
  render(<AISettings agent={port()} />);
  await screen.findByText("El audio se queda en tu hub.");
  const select = await shadowScreen.findByRole("combobox");
  const labels = (await selectOptions(select)).map((option) => option.textContent ?? "");
  expect(labels).toContain("En tu hub");
  expect(labels.join(" ")).not.toMatch(/whisper/i);
});
