import { noticeContent } from "../../design/test-overlay-dom";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { AppView } from "../../state/app-view";
import { MeetingOverlays } from "./MeetingOverlays";

const snapshot = (phase: "idle" | "recording") =>
  ({
    meeting: { phase, recording_id: "fixture", recent: [{ recording_id: "fixture" }] },
  }) as AppView;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("the recording failure is shown and closing it discards its message", async () => {
  const dismiss = vi.fn();
  render(
    <MeetingOverlays
      error="No hay permiso de micrófono."
      errorKind="fixable"
      onErrorDismiss={dismiss}
      launcherOpen={false}
      onLauncherClose={vi.fn()}
      send={vi.fn()}
      snapshot={snapshot("idle")}
    />,
  );
  expect((await noticeContent("alert")).textContent).toContain("No hay permiso de micrófono.");
  expect(dismiss).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Cerrar aviso" }));
  expect(dismiss).toHaveBeenCalledOnce();
  expect(screen.queryByRole("alert")).toBeNull();
});
