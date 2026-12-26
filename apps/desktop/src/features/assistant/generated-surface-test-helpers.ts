import type { ComponentProps } from "react";
import type { MessageList } from "orbit-ui/features/assistant/MessageList";

/** `MessageList`'s report, aborting the wait for a surface whose render failed with its cause. */
export function paintReport(paint: AbortController) {
  const report: NonNullable<ComponentProps<typeof MessageList>["report"]> = async (issue) => {
    paint.abort(new Error(`Surface render failed: ${issue.data?.cause ?? issue.code}`));
  };
  return report;
}

// The renderer is a lazy import: on a loaded machine the first one in a page took 2.7 s, longer
// than a poll waits. It defines the elements before inserting them. Stencil then paints each
// shadow root, which can happen after the host has been inserted.
export function waitForSurfacePaint(
  region: HTMLElement,
  signal: AbortSignal,
  painted: () => boolean,
): Promise<void> {
  if (signal.aborted) return Promise.reject(signal.reason);
  return new Promise((resolve, reject) => {
    const observer = new MutationObserver(check);
    const options = { childList: true, subtree: true };

    function stop() {
      observer.disconnect();
      signal.removeEventListener("abort", abort);
    }

    function abort() {
      stop();
      reject(signal.reason);
    }

    function check() {
      for (const host of region.querySelectorAll("*")) {
        if (host.shadowRoot) observer.observe(host.shadowRoot, options);
      }
      if (painted()) {
        stop();
        resolve();
      }
    }

    signal.addEventListener("abort", abort, { once: true });
    observer.observe(region, options);
    check();
  });
}

export function waitForInventoryPaint(region: HTMLElement, signal: AbortSignal): Promise<void> {
  return waitForSurfacePaint(region, signal, () => {
    const card = region.querySelector("ki-card")?.shadowRoot;
    const stat = region.querySelector("ki-stat")?.shadowRoot;
    const [first, second] = region.querySelectorAll("ki-button");
    return Boolean(
      card?.querySelector("slot") &&
      stat?.querySelector('[part="value"]') &&
      first?.shadowRoot?.querySelector("button") &&
      second?.shadowRoot?.querySelector("button"),
    );
  });
}
