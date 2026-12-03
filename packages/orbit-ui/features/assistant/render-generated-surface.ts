import {
  CATALOG_SCHEMA_VERSION,
  getCatalogEntry,
  renderUiSpec,
  type ActionEvent,
  type Catalog,
  type RenderDiagnostic,
} from "@kimen/catalog";
import { defineCustomElement as defineKiAlert } from "@kimen/elements/ki-alert";
import { defineCustomElement as defineKiBadge } from "@kimen/elements/ki-badge";
import { defineCustomElement as defineKiButton } from "@kimen/elements/ki-button";
import { defineCustomElement as defineKiCard } from "@kimen/elements/ki-card";
import { defineCustomElement as defineKiChart } from "@kimen/elements/ki-chart";
import { defineCustomElement as defineKiCheckbox } from "@kimen/elements/ki-checkbox";
import { defineCustomElement as defineKiDescription } from "@kimen/elements/ki-description";
import { defineCustomElement as defineKiDescriptionList } from "@kimen/elements/ki-description-list";
import { defineCustomElement as defineKiInput } from "@kimen/elements/ki-input";
import { defineCustomElement as defineKiList } from "@kimen/elements/ki-list";
import { defineCustomElement as defineKiListItem } from "@kimen/elements/ki-list-item";
import { defineCustomElement as defineKiNote } from "@kimen/elements/ki-note";
import { defineCustomElement as defineKiNumberInput } from "@kimen/elements/ki-number-input";
import { defineCustomElement as defineKiOption } from "@kimen/elements/ki-option";
import { defineCustomElement as defineKiSegment } from "@kimen/elements/ki-segment";
import { defineCustomElement as defineKiSegmentedControl } from "@kimen/elements/ki-segmented-control";
import { defineCustomElement as defineKiSelect } from "@kimen/elements/ki-select";
import { defineCustomElement as defineKiStat } from "@kimen/elements/ki-stat";
import { defineCustomElement as defineKiSwitch } from "@kimen/elements/ki-switch";
import { defineCustomElement as defineKiTable } from "@kimen/elements/ki-table";
import { defineCustomElement as defineKiTextarea } from "@kimen/elements/ki-textarea";
import { components, excluded_properties } from "../../../../contracts/genui/allowed.json";
import type { GeneratedUiAction } from "../../bridge/generated/GeneratedUiAction";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import { supportsSelectAnchoring } from "../../design/select-anchoring";
import { prepareNativeSelects } from "./GeneratedSurfaceSelect";
import "./generated-surface-tokens.css";

// Match the hub's one-form budgets: enough room for a nested table in a card
// while bounding this surface's payload and DOM work inside its history page.
const MAX_UI_BYTES = 16_384;
const MAX_UI_NODES = 64;
const MAX_UI_DEPTH = 12;

const allowed = new Set(components);
const excluded = new Set(Object.keys(excluded_properties));
const catalog: Catalog = {
  catalogSchemaVersion: CATALOG_SCHEMA_VERSION,
  components: Object.fromEntries(
    components.map((tag) => {
      const entry = getCatalogEntry(tag);
      if (entry === undefined) throw new Error("Missing Orbit chat UI component contract");
      const props = Object.fromEntries(
        Object.entries(entry.props).filter(
          ([name, prop]) => !excluded.has(name) && prop.format !== "url",
        ),
      );
      return [tag, { ...entry, props }];
    }),
  ),
};

// Kimen's per-element registrars bring their own runtime dependencies.
// The separate catalog and literal tree guard still restrict authored tags.
const elementRegistrars: Readonly<Record<string, () => void>> = {
  "ki-alert": defineKiAlert,
  "ki-badge": defineKiBadge,
  "ki-button": defineKiButton,
  "ki-card": defineKiCard,
  "ki-chart": defineKiChart,
  "ki-checkbox": defineKiCheckbox,
  "ki-description": defineKiDescription,
  "ki-description-list": defineKiDescriptionList,
  "ki-input": defineKiInput,
  "ki-list": defineKiList,
  "ki-list-item": defineKiListItem,
  "ki-note": defineKiNote,
  "ki-number-input": defineKiNumberInput,
  "ki-option": defineKiOption,
  "ki-segment": defineKiSegment,
  "ki-segmented-control": defineKiSegmentedControl,
  "ki-select": defineKiSelect,
  "ki-stat": defineKiStat,
  "ki-switch": defineKiSwitch,
  "ki-table": defineKiTable,
  "ki-textarea": defineKiTextarea,
};

for (const tag of components) {
  if (!tag.startsWith("ki-")) continue;
  if (tag === "ki-select" && !supportsSelectAnchoring()) continue;
  const define = elementRegistrars[tag];
  if (define === undefined) throw new Error("Missing Orbit chat UI component registration");
  define();
}

const diagnosticCauses = {
  "unsupported-version": "catalog_version",
  "size-budget": "size_budget",
  "node-count-budget": "node_budget",
  "depth-budget": "depth_budget",
  "url-origin": "url_policy",
  "url-scheme": "url_policy",
  "unavailable-icon": "unavailable_icon",
} as const;

export type RenderCause =
  | (typeof diagnosticCauses)[keyof typeof diagnosticCauses]
  | "catalog_validation"
  | "unlisted_component"
  | "excluded_property";

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** Kimen can expand blocks and permits some native primitives independently
 * of custom-element registration. Keep the submitted tree literal and closed. */
function treeRefusal(spec: unknown): RenderCause | undefined {
  if (!isRecord(spec)) return undefined;
  if (Object.hasOwn(spec, "catalogSchemaVersion")) return "catalog_validation";
  const pending = [spec.root];
  while (pending.length > 0) {
    const node = pending.pop();
    if (!isRecord(node)) continue;
    if (
      Object.hasOwn(node, "block") ||
      (typeof node.component === "string" && !allowed.has(node.component))
    ) {
      return "unlisted_component";
    }
    if (isRecord(node.props) && Object.keys(node.props).some((name) => excluded.has(name))) {
      return "excluded_property";
    }
    if (isRecord(node.slots)) {
      for (const children of Object.values(node.slots)) {
        if (Array.isArray(children)) pending.push(...children);
      }
    }
  }
  return undefined;
}

export type Gesture = Pick<GeneratedUiAction, "action" | "node_id" | "path" | "values">;

/** Kimen's data also includes activation props and event detail. */
function actionValues(spec: unknown, event: ActionEvent): Gesture {
  const pending = [{ node: isRecord(spec) ? spec.root : undefined, path: "root" }];
  while (pending.length > 0) {
    const current = pending.pop();
    if (!current || !isRecord(current.node)) continue;
    const { node, path } = current;
    if (path === event.path) {
      const keys = isRecord(node.collect) ? Object.keys(node.collect) : [];
      const values = Object.fromEntries(
        keys.flatMap((key) => {
          if (!Object.hasOwn(event.data, key)) return [];
          const value = event.data[key];
          return typeof value === "boolean" ||
            typeof value === "string" ||
            (typeof value === "number" && Number.isFinite(value))
            ? [[key, value] as const]
            : [];
        }),
      );
      return {
        action: event.action,
        ...(event.id === undefined ? { path } : { node_id: event.id }),
        values,
      };
    }
    if (!isRecord(node.slots)) continue;
    for (const [slot, children] of Object.entries(node.slots)) {
      if (Array.isArray(children)) {
        children.forEach((child: unknown, index) =>
          pending.push({ node: child, path: `${path}.slots.${slot}[${index}]` }),
        );
      }
    }
  }
  return { action: event.action, path: event.path, values: {} };
}

export function renderGeneratedSurface(
  surface: Element,
  ui: NonNullable<ChatMessage["ui"]>,
  submit: (gesture: Gesture) => void,
  blocked: () => boolean,
): RenderCause | undefined {
  const refusal = treeRefusal(ui.spec);
  if (refusal !== undefined) return refusal;
  const options = {
    catalog,
    catalogSchemaVersion: ui.catalog_version,
    allowedUrlOrigins: [],
    budgets: { maxBytes: MAX_UI_BYTES, maxNodes: MAX_UI_NODES, maxDepth: MAX_UI_DEPTH },
  };
  let input = ui.spec;
  let renderCatalog = catalog;
  if (!supportsSelectAnchoring()) {
    const prepared = prepareNativeSelects(input, options);
    if (!prepared.ok) return diagnosticCause(prepared.diagnostics[0]);
    input = prepared.spec;
    renderCatalog = prepared.catalog;
  }
  const result = renderUiSpec(input, {
    ...options,
    surface,
    catalog: renderCatalog,
    // A gesture we discard is local to this surface. Let the callback drop
    // it at once so Kimen never buffers it for delivery after the receipt.
    isLocalAction: blocked,
    onAction: (event) => submit(actionValues(ui.spec, event)),
  });
  return result.ok ? undefined : diagnosticCause(result.diagnostics[0]);
}

function diagnosticCause(diagnostic: RenderDiagnostic | undefined): RenderCause {
  const rule = diagnostic?.rule;
  return rule !== undefined && Object.hasOwn(diagnosticCauses, rule)
    ? diagnosticCauses[rule as keyof typeof diagnosticCauses]
    : "catalog_validation";
}
