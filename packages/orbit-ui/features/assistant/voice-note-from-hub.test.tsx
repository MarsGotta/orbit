import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AppCommand } from "../../bridge/generated";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import type { Refusal } from "../../bridge/refusal";
import { configureCopy } from "../../i18n";
import { receive } from "../../state/interceptor";
import { MessageList } from "./MessageList";

// «Reproducir» plays this Mac's copy of a voice note or, for a note this Mac
// does not keep (another Mac's), the hub's. Each refusal says why there is
// no audio, in both languages. Messages and ids are invented.

const OP = "3c1d9e2a-0000-4000-8000-000000000004";
const order: AppCommand = { command: "voice_note_audio", message_id: "nota-de-otro-mac" };

afterEach(() => {
  cleanup();
  configureCopy("es", ["es"], "Deimos");
});

function refused(refusal: Refusal): string | undefined {
  const { messages } = receive(
    [],
    { kind: "refusal", op: OP, refusal },
    { place: "assistant", command: order },
  );
  return messages.at(-1)?.text;
}

describe("a refused «Reproducir»", () => {
  it.each([
    ["es", "Ni este Mac ni el hub tienen el audio de esa nota de voz."],
    ["en", "Neither this Mac nor the hub has that voice note’s audio."],
  ] as const)("says neither this Mac nor the hub has the audio in %s", (language, text) => {
    configureCopy(language, [language], "Deimos");
    expect(
      refused({ code: "not_found", resource: "voice_note", retry: { kind: "after_fix" } }),
    ).toBe(text);
  });

  it.each([
    ["es", "Sin conexión con el hub. Comprueba la red. Orbit vuelve a conectar solo."],
    ["en", "No connection to the hub. Check the network. Orbit reconnects automatically."],
  ] as const)("says the hub is not connected in %s", (language, text) => {
    configureCopy(language, [language], "Deimos");
    expect(
      refused({ code: "hub_unreachable", since_ms: null, retry: { kind: "check_outcome" } }),
    ).toBe(text);
  });

  it.each([
    ["es", "El recurso audio ocupa 9.000.000 bytes; el máximo es 8.388.608."],
    ["en", "Resource audio is 9,000,000 bytes; the maximum is 8,388,608."],
  ] as const)("says the audio is over its ceiling, with both numbers, in %s", (language, text) => {
    configureCopy(language, [language], "Deimos");
    expect(
      refused({
        code: "too_large",
        resource: "audio",
        bytes: 9_000_000,
        max_bytes: 8_388_608,
        retry: { kind: "after_fix" },
      }),
    ).toBe(text);
  });

  it.each([
    [
      "es",
      "El audio que mandó el hub no es el de esa nota de voz: no coincide con su sha256 (48.000 bytes recibidos).",
    ],
    [
      "en",
      "The audio the hub sent isn’t that voice note’s: it doesn’t match its sha256 (48,000 bytes received).",
    ],
  ] as const)("says the audio does not match its sha256 in %s", (language, text) => {
    configureCopy(language, [language], "Deimos");
    expect(
      refused({
        code: "hub_reply_invalid",
        field: "sha256",
        received_bytes: 48_000,
        retry: { kind: "check_outcome" },
      }),
    ).toBe(text);
  });
});

describe("a voice note of another Mac whose audio the hub keeps", () => {
  it("plays: it is asked for, waits while it comes, and sounds when it arrives", async () => {
    const played = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    const note: ChatMessage = {
      id: "nota-de-otro-mac",
      role: "user",
      text: "Lo que dije en el otro Mac",
      at_ms: 1,
      streaming: false,
      receipts: [],
      voice: {
        duration_ms: 2_000,
        transcript: "Lo que dije en el otro Mac",
        audio_available: true,
      },
    };
    let answer: () => void = () => undefined;
    const sent: AppCommand[] = [];
    const send = (command: AppCommand) => {
      sent.push(command);
      return new Promise<void>((resolve) => {
        answer = resolve;
      });
    };
    const view = render(<MessageList messages={[note]} send={send} />);
    const button = screen.getByRole("button", { name: "Reproducir nota de voz" });
    expect((button as HTMLButtonElement).disabled).toBe(false);
    await userEvent.click(button);
    expect(sent).toEqual([order]);
    expect(button.getAttribute("aria-busy")).toBe("true");
    view.rerender(
      <MessageList
        messages={[note]}
        send={send}
        voiceAudio={{ message_id: "nota-de-otro-mac", format: "wav", bytes_base64: "UklGRg==" }}
      />,
    );
    answer();
    await waitFor(() => expect(played).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(button.getAttribute("aria-busy")).toBeNull());
    played.mockRestore();
  });
});
