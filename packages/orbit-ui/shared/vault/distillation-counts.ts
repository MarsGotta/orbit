import type { Distillation } from "../../bridge/generated/Distillation";
import type { DistillationChange } from "../../bridge/generated/DistillationChange";
export function countChanges(changes: DistillationChange[]) {
  return changes
    .filter((change) => change.include)
    .reduce((n, change) => n + change.properties.length + change.lines.length, 0);
}
export function countNotes(proposal: Distillation) {
  return proposal.changes.filter((change) => change.include).length;
}
