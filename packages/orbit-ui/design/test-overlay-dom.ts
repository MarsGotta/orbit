import { act } from "@testing-library/react";
import { shadowScreen } from "../test-shadow-screen";

// jsdom has no top layer. The browser project exercises layout, native
// dialog dismissal, Tab order and actual pointer activation.
// Stencil uses the handler property to recognize the browser event name.
Object.defineProperty(window, "onpointerdown", { configurable: true, value: null });

const openPopovers = new WeakSet<HTMLElement>();
const matches = HTMLElement.prototype.matches;

HTMLElement.prototype.matches = function (selector: string) {
  if (selector === ":popover-open") return openPopovers.has(this);
  if (selector === ":modal") return this instanceof HTMLDialogElement && this.open;
  return matches.call(this, selector);
};

HTMLElement.prototype.showPopover = function () {
  openPopovers.add(this);
};
HTMLElement.prototype.hidePopover = function () {
  openPopovers.delete(this);
};
HTMLElement.prototype.checkVisibility = function () {
  return !this.closest("[hidden]");
};
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
  this.addEventListener(
    "cancel",
    (event) => {
      if (!event.defaultPrevented) this.close();
    },
    { once: true },
  );
};
HTMLDialogElement.prototype.close = function () {
  if (!this.open) return;
  this.open = false;
  this.dispatchEvent(new Event("close"));
};

globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

function lightContent(surface: HTMLElement): HTMLElement {
  const root = surface.getRootNode();
  return root instanceof ShadowRoot ? (root.host as HTMLElement) : surface;
}

/** Find the named dialog, then query the content supplied in its slots. */
export async function overlayContent(name?: string | RegExp) {
  return lightContent(await shadowScreen.findByRole("dialog", { name }));
}

/** Find the live region before reading the message and actions it projects. */
export async function noticeContent(role: "alert" | "status") {
  // Stencil renders pending updates on a frame. Keep the tests' fake
  // expiry clock untouched while waiting for the live region to render.
  await act(async () => {
    await new Promise<void>((ready) => requestAnimationFrame(() => ready()));
  });
  return lightContent(shadowScreen.getByRole(role));
}
