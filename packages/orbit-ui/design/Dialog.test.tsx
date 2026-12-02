import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { shadowScreen } from "../test-shadow-screen";
import "./test-overlay-dom";
import { Dialog } from "./Dialog";

afterEach(cleanup);

function Launcher({ onClose = () => undefined }: { onClose?: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)} type="button">
        Nueva grabación
      </button>
      {open && (
        <Dialog
          onClose={() => {
            onClose();
            setOpen(false);
          }}
          subtitle="Elige qué audio grabar"
          title="Nueva grabación"
        >
          <label htmlFor="meeting-title">Título</label>
          <input id="meeting-title" />
        </Dialog>
      )}
    </>
  );
}

it("is a modal dialog named by its title, with focus on its first field", async () => {
  render(<Launcher />);
  fireEvent.click(screen.getByRole("button", { name: "Nueva grabación" }));
  const dialog = await shadowScreen.findByRole("dialog", { name: "Nueva grabación" });
  expect(dialog.matches(":modal")).toBe(true);
  expect(document.activeElement).toBe(screen.getByLabelText("Título"));
});

it("closes with Esc and gives the focus back to the button that opened it", async () => {
  const onClose = vi.fn();
  render(<Launcher onClose={onClose} />);
  const opener = screen.getByRole("button", { name: "Nueva grabación" });
  opener.focus();
  fireEvent.click(opener);
  const dialog = await shadowScreen.findByRole("dialog", { name: "Nueva grabación" });
  // WebKit dispatches this native cancel event when Escape requests closure.
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  expect(shadowScreen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
});

it("closes with a press outside it, not with one inside", async () => {
  const onClose = vi.fn();
  render(<Launcher onClose={onClose} />);
  fireEvent.click(screen.getByRole("button", { name: "Nueva grabación" }));
  const dialog = await shadowScreen.findByRole("dialog");
  fireEvent.pointerDown(screen.getByLabelText("Título"));
  fireEvent.click(screen.getByLabelText("Título"));
  expect(onClose).not.toHaveBeenCalled();
  vi.spyOn(dialog, "getBoundingClientRect").mockReturnValue(new DOMRect(100, 100, 300, 200));
  fireEvent(dialog, new MouseEvent("pointerdown", { bubbles: true, clientX: 10, clientY: 10 }));
  fireEvent.click(dialog, { clientX: 10, clientY: 10 });
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
});

it("the × closes it too", () => {
  const onClose = vi.fn();
  render(<Launcher onClose={onClose} />);
  fireEvent.click(screen.getByRole("button", { name: "Nueva grabación" }));
  fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
  expect(onClose).toHaveBeenCalledOnce();
});
