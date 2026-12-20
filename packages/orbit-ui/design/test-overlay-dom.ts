import { act } from "@testing-library/react";
import { shadowScreen } from "../test-shadow-screen";

// jsdom has no top layer. The browser project exercises layout, native
// dialog dismissal, Tab order and actual pointer activation.
// Stencil uses the handler property to recognize the browser event name.
Object.defineProperty(window, "onpointerdown", { configurable: true, value: null });

const openPopovers = new WeakSet<Element>();
const matches = Element.prototype.matches;

function matchesState(element: Element, selector: string) {
  if (selector === ":popover-open") return openPopovers.has(element);
  if (selector === ":modal") return element instanceof HTMLDialogElement && element.open;
  return matches.call(element, selector);
}

// On every element, SVG included: jsdom's engine takes about a third of a
// second to refuse `:modal`, and Kimen's dialog asks each node it walks,
// also inside a list (`:modal, [data-ki-edge]`).
Element.prototype.matches = function (this: Element, selector: string) {
  if (!/:modal|:popover-open/.test(selector) || !selector.includes(",")) {
    return matchesState(this, selector);
  }
  return selector.split(",").some((part) => matchesState(this, part.trim()));
} as Element["matches"];

HTMLElement.prototype.showPopover = function () {
  openPopovers.add(this);
};
HTMLElement.prototype.hidePopover = function () {
  openPopovers.delete(this);
};
HTMLElement.prototype.checkVisibility = function () {
  return !this.closest("[hidden]");
};
// Kimen's dialog moves its entry focus only to a control with a layout box.
// jsdom lays nothing out: a visible element stands for one empty box.
HTMLElement.prototype.getClientRects = function () {
  const boxes = this.checkVisibility() ? [new DOMRect()] : [];
  return Object.assign(boxes, { item: (index: number) => boxes[index] ?? null });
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
