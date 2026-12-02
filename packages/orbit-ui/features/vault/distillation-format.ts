import type { Distillation } from "../../bridge/generated/Distillation";

export function pending(proposal: Distillation) {
  return ["proposed", "failed", "stale", "recovery_required"].includes(proposal.status);
}
export function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  return typeof value === "string" ? value : JSON.stringify(value);
}
export function quoteTime(ms: number) {
  const seconds = Math.floor(ms / 1000);
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}
export function noteName(proposal: Distillation, path: string) {
  return (
    proposal.changes.find((change) => change.path === path)?.title ??
    path.split("/").pop()?.replace(/\.md$/, "").replaceAll("-", " ") ??
    path
  );
}
