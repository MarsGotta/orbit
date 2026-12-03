// Older supported WebKit builds can open the popover but cannot anchor it.
export function supportsSelectAnchoring() {
  return globalThis.CSS?.supports?.("position-area", "bottom") !== false;
}
