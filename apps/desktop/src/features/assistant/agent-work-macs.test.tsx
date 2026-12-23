import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AgentWork } from "orbit-ui/bridge/generated/AgentWork";
import type { ChatMessage } from "orbit-ui/bridge/generated/ChatMessage";
import type { Notice } from "orbit-ui/bridge/generated/Notice";
import type { WorkItem } from "orbit-ui/bridge/generated/WorkItem";
import { AgentWorkView, workSummary } from "orbit-ui/features/assistant/AgentWork";
import { MessageList } from "orbit-ui/features/assistant/MessageList";
import { configureCopy } from "orbit-ui/i18n";
import { receive } from "orbit-ui/state/interceptor";
import { shadowScreen } from "orbit-ui/test-shadow-screen";

// Each step of the agent that used another Mac names it, and a Mac known to
// be disconnected carries a mark that says so on hover. A step on this Mac
// names none, and a Mac the chat knows nothing of has no mark.

const THIS_MAC = "mac-este";
const MAC_A = { id: "mac-a", name: "Mac de prueba A" };
const MAC_B = { id: "mac-b", name: "Mac de prueba B" };
const MAC_C = { id: "mac-c", name: "Mac de prueba C" };
const NOW = new Date(2026, 11, 23, 12, 0).getTime();
const SEEN_TODAY = new Date(2026, 11, 23, 10, 42).getTime();
const SEEN_BEFORE = new Date(2026, 11, 21, 18, 5).getTime();

const macs = {
  device_id: THIS_MAC,
  devices: {
    [THIS_MAC]: { state: "connected" as const },
    [MAC_A.id]: { state: "connected" as const },
    [MAC_B.id]: { state: "disconnected" as const, last_seen_ms: SEEN_TODAY },
  },
};

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  configureCopy("es", ["es-ES"], "Atlas");
});

function step(id: string, device?: { id: string; name: string }): WorkItem {
  return {
    id,
    kind: "tool",
    phase: "completed",
    label: "Mirando la pantalla",
    subject: "la pantalla",
    steps: [],
    ...(device === undefined ? {} : { device }),
  };
}

function ended(items: WorkItem[], devices: AgentWork["devices"]): AgentWork {
  return {
    turn_id: "turno-1",
    started_at_ms: 1_000,
    ended_at_ms: 6_000,
    items,
    tools: items.length,
    subjects: ["la pantalla"],
    devices,
  };
}

/** The steps, as they show once the folded line is open. */
async function openSteps(work: AgentWork) {
  render(<AgentWorkView inFlight macs={macs} work={{ ...work, ended_at_ms: undefined }} />);
}

describe("the Mac of each step", () => {
  it("a step on this Mac names no Mac", async () => {
    await openSteps(ended([step("aqui", { id: THIS_MAC, name: "Mac de prueba" })], []));
    expect(await shadowScreen.findByText("Mirando la pantalla")).toBeTruthy();
    expect(shadowScreen.queryByText(/ · en /)).toBeNull();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("a step on another Mac that is connected names it, without a mark", async () => {
    await openSteps(ended([step("alli", MAC_A)], [MAC_A]));
    expect(await shadowScreen.findByText("Mirando la pantalla · en Mac de prueba A")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("a step on another Mac that is disconnected names it, with a mark that says since when", async () => {
    vi.useFakeTimers({ now: NOW, toFake: ["Date"] });
    await openSteps(ended([step("alli", MAC_B)], [MAC_B]));
    expect(await shadowScreen.findByText("Mirando la pantalla · en Mac de prueba B")).toBeTruthy();
    const mark = screen.getByRole("img", {
      name: "Mac de prueba B no está conectado desde las 10:42",
    });
    expect(mark.getAttribute("title")).toBe("Mac de prueba B no está conectado desde las 10:42");
    cleanup();
    const earlier = {
      ...macs,
      devices: { [MAC_B.id]: { state: "disconnected" as const, last_seen_ms: SEEN_BEFORE } },
    };
    render(<AgentWorkView inFlight macs={earlier} work={ended([step("alli", MAC_B)], [MAC_B])} />);
    expect(
      screen.getByRole("img", { name: "Mac de prueba B no está conectado desde el 21 dic" }),
    ).toBeTruthy();
    cleanup();
    const unseen = { ...macs, devices: { [MAC_B.id]: { state: "disconnected" as const } } };
    render(<AgentWorkView inFlight macs={unseen} work={ended([step("alli", MAC_B)], [MAC_B])} />);
    expect(screen.getByRole("img", { name: "Mac de prueba B no está conectado" })).toBeTruthy();
  });

  it("a step on a Mac the chat knows nothing of names it, without a mark", async () => {
    await openSteps(ended([step("alli", MAC_C)], [MAC_C]));
    expect(await shadowScreen.findByText("Mirando la pantalla · en Mac de prueba C")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
    cleanup();
    // No `devices` at all (an older hub, a lost link): every Mac is unknown.
    render(
      <AgentWorkView
        inFlight
        macs={{ device_id: THIS_MAC }}
        work={ended([step("alli", MAC_B)], [MAC_B])}
      />,
    );
    expect(await shadowScreen.findByText("Mirando la pantalla · en Mac de prueba B")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });
});

describe("the folded line of an answer", () => {
  const question: ChatMessage = {
    id: "turno-1",
    role: "user",
    text: "¿Qué hay en pantalla?",
    at_ms: 1_000,
    streaming: false,
    voice: null,
    receipts: [],
  };

  it("names the two Macs the turn used, and marks the one that is not connected", () => {
    vi.useFakeTimers({ now: NOW, toFake: ["Date"] });
    const work = ended([step("a", MAC_A), step("b", MAC_B)], [MAC_A, MAC_B]);
    expect(workSummary(work, macs)).toBe(
      "Usó la pantalla · 2 pasos · en Mac de prueba A y Mac de prueba B · 5 s",
    );
    render(
      <MessageList
        macs={macs}
        messages={[
          question,
          {
            ...question,
            id: "2",
            role: "assistant",
            text: "Respuesta sintética",
            work: {
              started_at_ms: 1_000,
              ended_at_ms: 6_000,
              tools: 2,
              subjects: ["la pantalla"],
              devices: [MAC_A, MAC_B],
            },
          },
        ]}
        send={() => undefined}
      />,
    );
    expect(
      screen.getByText("Usó la pantalla · 2 pasos · en Mac de prueba A y Mac de prueba B · 5 s"),
    ).toBeTruthy();
    expect(screen.getAllByRole("img").map((mark) => mark.getAttribute("aria-label"))).toEqual([
      "Mac de prueba B no está conectado desde las 10:42",
    ]);
  });

  it("says this Mac beside another, and nothing when every step was on this Mac", () => {
    const here = { id: THIS_MAC, name: "Mac de prueba" };
    expect(workSummary(ended([step("a", here), step("b", MAC_A)], [here, MAC_A]), macs)).toBe(
      "Usó la pantalla · 2 pasos · en este Mac y Mac de prueba A · 5 s",
    );
    expect(workSummary(ended([step("a", here)], [here]), macs)).toBe(
      "Usó la pantalla · 1 paso · 5 s",
    );
  });
});

describe("a conversation the hub does not have", () => {
  function shown(): string | undefined {
    const notice: Notice = { code: "assistant_session_not_found", op: "op-sesion", data: {} };
    return receive([], { kind: "notice", notice }).messages[0]?.text;
  }

  it("does not blame the Mac, in either language", () => {
    configureCopy("es", ["es-ES"], "Atlas");
    expect(shown()).toBe("Esa conversación ya no está en tu hub. Escribe en una nueva.");
    configureCopy("en", ["en"], "Atlas");
    expect(shown()).toBe("That conversation is no longer on your hub. Start a new one.");
  });
});
