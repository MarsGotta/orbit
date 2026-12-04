type ContrastPair = readonly [
  paint: string,
  background: string,
  minimum: number,
  underlay?: string,
];

export const TEXT_AA = 4.5;
export const CONTROL_AA = 3;
const neutralSurfaces = ["surface-s0", "surface-s1", "surface-s2", "surface-s3"];
export const contrastPairs: ContrastPair[] = [
  ...neutralSurfaces.flatMap((surface): ContrastPair[] => [
    ["text-high-em", surface, TEXT_AA],
    ["text-med-em", surface, TEXT_AA],
    ["text-low-em", surface, TEXT_AA],
    ["text-primary-high-em", surface, TEXT_AA],
    ["outline-control", surface, CONTROL_AA],
    ["outline-control-hover", surface, CONTROL_AA],
    ["focus-ring-color", surface, CONTROL_AA],
  ]),
  ...["neutral", "danger", "success"].flatMap((tone): ContrastPair[] =>
    ["rest", "hover", "active"].map((state) => [
      `button-primary-${tone}-${state}-fg`,
      `button-primary-${tone}-${state}-bg`,
      TEXT_AA,
    ]),
  ),
  ...["danger", "success", "warning", "info"].flatMap((tone): ContrastPair[] =>
    neutralSurfaces.map((surface) => [`badge-${tone}-fg`, `badge-${tone}-bg`, TEXT_AA, surface]),
  ),
  ["input-rest-border", "input-rest-bg", CONTROL_AA],
  ["input-hover-border", "input-hover-bg", CONTROL_AA],
  ["input-invalid-border", "input-invalid-bg", CONTROL_AA],
  ["input-rest-placeholder-fg", "input-rest-bg", TEXT_AA],
  ["textarea-rest-border", "textarea-rest-bg", CONTROL_AA],
  ["number-input-field-border", "number-input-field-bg", CONTROL_AA],
  ["select-rest-border", "select-rest-bg", CONTROL_AA],
  ["select-hover-border", "select-hover-bg", CONTROL_AA],
  ["checkbox-unchecked-rest-border", "surface-s2", CONTROL_AA],
  ["checkbox-checked-rest-fg", "checkbox-checked-rest-bg", CONTROL_AA],
  ["radio-unselected-rest-border", "radio-unselected-rest-bg", CONTROL_AA],
  ["radio-unselected-hover-border", "radio-unselected-hover-bg", CONTROL_AA],
  ["switch-unchecked-rest-border", "surface-s2", CONTROL_AA],
  ["switch-checked-rest-thumb", "switch-checked-rest-track", CONTROL_AA],
  ["switch-checked-hover-thumb", "switch-checked-hover-track", CONTROL_AA],
  ["switch-checked-active-thumb", "switch-checked-active-track", CONTROL_AA],
  ["button-outline-rest-border", "surface-s2", CONTROL_AA],
  ["button-outline-hover-border", "button-outline-hover-bg", CONTROL_AA],
  ["segmented-selected-fg", "segmented-selected-bg", TEXT_AA],
  ...[
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "div-above",
    "div-below",
    "div-mid",
    "neutral",
    "seq-1",
    "seq-2",
    "seq-3",
    "seq-4",
    "seq-5",
    "seq-6",
  ].map((series): ContrastPair => [`color-chart-${series}`, "chart-bg", CONTROL_AA]),
  ...["keyword", "string", "number", "function", "comment", "line-number"].map(
    (part): ContrastPair => [`code-${part}`, "code-bg", TEXT_AA],
  ),
];
