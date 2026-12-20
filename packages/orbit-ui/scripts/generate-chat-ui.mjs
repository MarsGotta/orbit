import console from "node:console";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import process from "node:process";
import { URL } from "node:url";
import { catalogData, getCatalogEntry, restrictCatalog, validateUiSpec } from "@kimen/catalog";
import { uiSpecJsonSchema } from "@kimen/emitter/compact";
import { catalogPrompt } from "@kimen/emitter/prompt";

const allowed = new URL("../../../contracts/genui/allowed.json", import.meta.url);
const destination = new URL("../../../server/orbit_hub/genui/artifacts/", import.meta.url);
const { components, excluded_properties } = JSON.parse(await readFile(allowed, "utf8"));
const constants = new URL("../../../contracts/constants.json", import.meta.url);
const bounds = new Map(
  JSON.parse(await readFile(constants, "utf8")).map(({ name, value }) => [name, value]),
);
const excluded = new Set(Object.keys(excluded_properties));
for (const name of components) {
  for (const [prop, entry] of Object.entries(catalogData.components[name]?.props ?? {})) {
    if (entry.format === "url") excluded.add(prop);
  }
}
const permittedProps = (props) =>
  Object.fromEntries(Object.entries(props).filter(([name]) => !excluded.has(name)));
// Kimen derives host artifacts only from a catalog narrowed by restrictCatalog.
const catalog = restrictCatalog(
  catalogData,
  Object.fromEntries(
    components.map((name) => {
      // The structural catalog omits component prose that describes behaviors
      // outside chat, such as a card linking elsewhere or a button opening a dialog.
      const entry = getCatalogEntry(name);
      if (!entry) throw new Error(`Unknown neutral catalog component ${name}`);
      return [name, { ...entry, props: permittedProps(entry.props) }];
    }),
  ),
);
const options = { components, target: "draft-2020-12" };

function artifact(result) {
  if (!result.ok) throw new Error(JSON.stringify(result.issues));
  return result.artifact;
}

const json = (value) => JSON.stringify(value, null, 2) + "\n";
const schema = artifact(uiSpecJsonSchema(catalog, options));
// A restricted catalog states the collection and action rules only for the props it offers.
const prompt = artifact(
  catalogPrompt(catalog, { ...options, verbosity: "compact", guidance: "available-props" }),
);

// Expansion can introduce nodes outside the tree the hub counts. Orbit only
// offers literal nodes. A new component also needs review of its URL properties.
for (const name of Object.keys(schema.$defs)) {
  if (name.startsWith("block:")) throw new Error(`Chat UI cannot offer the ${name} block`);
}
// The emitter adds plot-specific fields from its own chart contracts.
const chart = schema.$defs["ki-chart"].properties.props;
for (const plot of chart.anyOf) {
  if (plot.required.some((prop) => excluded.has(prop))) {
    throw new Error("Chat UI cannot offer charts with mandatory navigation props");
  }
  plot.properties = permittedProps(plot.properties);
}

// Announce only the document grammar. The specialized branches stay in the
// hub's validator and the translator's component lookup.
const actionName = schema.properties.actions.items;
const node = {
  type: "object",
  additionalProperties: false,
  required: ["component"],
  properties: {
    component: { type: "string", enum: components },
    id: schema.$defs["ki-button"].properties.id,
    props: { type: "object" },
    slots: {
      type: "object",
      additionalProperties: {
        type: "array",
        items: { anyOf: [{ type: "string" }, { $ref: "#/$defs/node" }] },
      },
    },
    action: {
      anyOf: [actionName, { type: "object", minProperties: 1, additionalProperties: actionName }],
    },
    collect: schema.$defs["ki-button"].properties.collect,
  },
};
const componentLookup = {
  name: "ui_components",
  description: "Read props, slots, actions, limits and examples for selected Orbit UI components.",
  annotations: { readOnlyHint: true, openWorldHint: false },
  inputSchema: {
    type: "object",
    additionalProperties: false,
    required: ["names"],
    properties: {
      names: {
        type: "array",
        items: node.properties.component,
        minItems: 1,
        maxItems: bounds.get("MAX_UI_COMPONENT_NAMES"),
      },
    },
  },
};
const tool = {
  name: "emit_ui",
  description:
    "Publish one declarative Kimen surface in this Orbit chat turn. Use ui_components to read the contract for the components you plan to use. Supply optional plain-text fallback.",
  inputSchema: {
    $schema: schema.$schema,
    type: "object",
    additionalProperties: false,
    required: schema.required,
    properties: {
      ...schema.properties,
      fallback: {
        type: "string",
        description: "Optional plain-text equivalent for Orbit clients.",
      },
    },
    $defs: { node },
  },
};

// Native table parts need a parent, and a chart needs a valid plot and data.
const exampleNode = (component, children = [], props) => ({
  component,
  ...(children.length ? { slots: { "": children } } : {}),
  ...(props ? { props } : {}),
});
const table = exampleNode("table", [
  exampleNode("caption", ["Bay schedule"]),
  exampleNode("thead", [exampleNode("tr", [exampleNode("th", ["Bay"])])]),
  exampleNode("tbody", [exampleNode("tr", [exampleNode("td", ["Four"])])]),
]);
const composedExamples = {
  "ki-button": exampleNode("ki-button", ["Show schedule"], { type: "button" }),
  "ki-chart": exampleNode("ki-chart", [], {
    type: "bar",
    heading: "Loads by bay",
    description: "Bay four received three loads",
    data: { rows: [{ bay: "Four", loads: 3 }] },
    x: { field: "bay", type: "nominal" },
    y: { field: "loads", type: "quantitative" },
  }),
  "ki-description-list": exampleNode(
    "ki-description-list",
    [exampleNode("ki-description", ["Four"], { name: "Bay" })],
    { label: "Schedule" },
  ),
  "ki-table": exampleNode("ki-table", [table]),
};
function contains(node, name) {
  return (
    node.component === name ||
    Object.values(node.slots ?? {}).some((children) =>
      children.some((child) => typeof child === "object" && contains(child, name)),
    )
  );
}
const examples = Object.fromEntries(
  components.map((name) => {
    const guidance = artifact(catalogPrompt(catalog, { components: [name], verbosity: "compact" }));
    const example = guidance.match(/## Example \(valid\)\n```json\n([\s\S]*?)\n```/);
    const root = composedExamples[name];
    const spec = root
      ? { version: 1, root }
      : example
        ? JSON.parse(example[1])
        : { version: 1, root: table };
    if (!contains(spec.root, name)) throw new Error(`No example renders ${name}`);
    const report = validateUiSpec(spec, { catalog, allowedUrlOrigins: [] });
    if (!report.ok)
      throw new Error(`Invalid example for ${name}: ${JSON.stringify(report.issues)}`);
    return [name, spec];
  }),
);

const files = {
  "ui-spec.schema.json": json(schema),
  "emit-ui.tool.json": json(tool),
  "ui-components.tool.json": json(componentLookup),
  "catalog-examples.json": json(examples),
  "catalog-prompt.txt": [
    "Orbit chat accepts declarative components from the list below.",
    `Emit at most ${bounds.get("MAX_UI_SURFACES")} surface per response, up to ${bounds.get("MAX_UI_BYTES")} UTF-8 bytes with fallback, ${bounds.get("MAX_UI_NODES")} nodes and depth ${bounds.get("MAX_UI_DEPTH")} counting the root as one.`,
    "Use text and inline data. Skip links, downloads, outside media, dialog commands and page blocks.",
    "Pass an optional plain-text fallback for clients that display text.",
    "",
    prompt.trimEnd(),
    "",
  ].join("\n"),
};

if (process.argv.includes("--check")) {
  for (const [file, contents] of Object.entries(files)) {
    const current = await readFile(new URL(file, destination), "utf8").catch((error) => {
      if (error.code === "ENOENT") return null;
      throw error;
    });
    if (current !== contents) {
      console.error(`${file} is stale. Run node packages/orbit-ui/scripts/generate-chat-ui.mjs`);
      process.exitCode = 1;
    }
  }
} else {
  await mkdir(destination, { recursive: true });
  for (const [file, contents] of Object.entries(files)) {
    await writeFile(new URL(file, destination), contents);
  }
}
