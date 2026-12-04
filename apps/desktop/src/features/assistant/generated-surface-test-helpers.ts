// The lazy renderer defines the elements before inserting them. Stencil then
// paints each shadow root, which can happen after the host has been inserted.
export function waitForInventoryPaint(region: HTMLElement, signal: AbortSignal): Promise<void> {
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
      const card = region.querySelector("ki-card")?.shadowRoot;
      const stat = region.querySelector("ki-stat")?.shadowRoot;
      const [first, second] = region.querySelectorAll("ki-button");
      for (const root of [card, stat, first?.shadowRoot, second?.shadowRoot]) {
        if (root) observer.observe(root, options);
      }
      if (
        card?.querySelector("slot") &&
        stat?.querySelector('[part="value"]') &&
        first?.shadowRoot?.querySelector("button") &&
        second?.shadowRoot?.querySelector("button")
      ) {
        stop();
        resolve();
      }
    }

    signal.addEventListener("abort", abort, { once: true });
    observer.observe(region, options);
    check();
  });
}
