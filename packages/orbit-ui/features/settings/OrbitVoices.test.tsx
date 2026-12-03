import { chooseOption } from "../../design/Select.test-utils";
import { shadowScreen } from "../../test-shadow-screen";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { VoiceCard } from "../assistant/agents/VoiceCard";
import { OrbitVoices } from "./OrbitVoices";
import type { AgentConfig } from "../../bridge/generated/AgentConfig";

afterEach(cleanup);

it("previews the settings agent and can return its selection to the default", async () => {
  const send = vi.fn();
  const order = vi.fn();
  const config = {
    voice_id: "birch",
    voices: [{ id: "birch", provider_id: "cedar", model: "fixture", voice: "birch" }],
  } as AgentConfig;
  render(
    <VoiceCard
      agentId="vega"
      busy={false}
      config={config}
      feedback={null}
      order={order}
      send={send}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Oír la voz" }));
  expect(send).toHaveBeenCalledWith({
    command: "speak",
    message_id: "voice-preview-vega",
    agent_id: "vega",
    text: "Hola. Así suena mi voz en Orbit.",
  });
  await chooseOption(
    await shadowScreen.findByRole("combobox", { name: "Voz de este agente" }),
    "Usar la voz por defecto",
  );
  expect(order).toHaveBeenCalledWith({ call: "voice", agent_id: "vega", voice_id: null }, "voice");
});

it("sets the default to a saved Orbit voice", async () => {
  const call = vi.fn();
  render(
    <OrbitVoices
      view={{
        settings: {
          providers: [],
          functions: [],
          voices: [{ id: "birch", provider_id: "cedar", model: "fixture", voice: "birch" }],
        },
        busy: false,
        error: "",
        errorPlace: "",
        feedback: "",
        call,
      }}
    />,
  );
  await chooseOption(
    await shadowScreen.findByRole("combobox", { name: "Voz por defecto" }),
    "birch · cedar",
  );
  expect(call).toHaveBeenCalledWith({ call: "ai_default_voice", voice_id: "birch" });
});
