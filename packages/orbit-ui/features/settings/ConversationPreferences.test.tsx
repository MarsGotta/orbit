import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { chooseOption, selectValue } from "../../design/Select.test-utils";
import { shadowScreen } from "../../test-shadow-screen";
import { CopyProvider } from "../../i18n/CopyProvider";
import type { AppView } from "../../state/app-view";
import type { AgentPort } from "../../shared/agent/agent-port";
import SettingsView from "./SettingsView";

afterEach(cleanup);

it.each([
  ["es", "Tono", "Lo que Orbit sabe de ti", "Guardar", "Idioma de respuesta"],
  ["en", "Tone", "What Orbit knows about you", "Save", "Response language"],
] as const)(
  "edits the owner's preferences in %s",
  async (language, tone, about, save, responseLanguage) => {
    const agent = vi.fn<AgentPort>(async (call) => ({
      call,
      outcome: {
        outcome: "conversation_preferences",
        settings: {
          preferences:
            call.call === "save_conversation_preferences"
              ? call.preferences
              : { language: "auto", tone: "", about_you: "" },
          max_tone_bytes: 256,
          max_about_you_bytes: 4096,
        },
      },
    }));
    render(
      <CopyProvider choice={language}>
        <SettingsView
          agent={agent}
          error={null}
          snapshot={
            {
              settings: {
                hub: { paired: true },
                agents: [],
                permissions: {},
                versions: { app: "0.17.1" },
                update: { state: "idle" },
                profile: { name: "Ada" },
              },
            } as unknown as AppView
          }
          onReopenOnboarding={vi.fn()}
          send={vi.fn()}
        />
      </CopyProvider>,
    );
    const select = await shadowScreen.findByRole("combobox", { name: responseLanguage });
    expect(selectValue(select)).toBe("auto");
    const preference = language === "es" ? "en" : "auto";
    if (preference === "en") await chooseOption(select, "English");
    fireEvent.change(await screen.findByRole("textbox", { name: tone }), {
      target: { value: "Brief" },
    });
    fireEvent.change(screen.getByRole("textbox", { name: about }), {
      target: { value: "I run Birch Workshop." },
    });
    fireEvent.click(screen.getByRole("button", { name: save }));
    await waitFor(() =>
      expect(agent).toHaveBeenLastCalledWith({
        call: "save_conversation_preferences",
        preferences: { language: preference, tone: "Brief", about_you: "I run Birch Workshop." },
      }),
    );
  },
);
