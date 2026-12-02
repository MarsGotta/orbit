import { readdirSync } from "node:fs";
import { relative, resolve, sep } from "node:path";
import eslint from "@eslint/js";
import tseslint from "typescript-eslint";
import ts from "typescript";

const sourceRules = {
  "@typescript-eslint/no-explicit-any": "error",
  "max-lines": ["error", { max: 200, skipBlankLines: true, skipComments: true }],
  "max-lines-per-function": ["error", { max: 60, skipBlankLines: true, skipComments: true }],
};

// The package is what any frame can show, so nothing here may name a frame.
// Inside the package imports are relative; only a frame uses its name.
// noInlineConfig: a comment cannot switch this off.
const boundaries = {
  patterns: [
    {
      group: ["@tauri-apps/*"],
      message: "The shared package may not import Tauri: that belongs to a frame.",
    },
    {
      group: ["orbit-ui", "orbit-ui/*"],
      message: "Inside the package imports are relative, not by the package's own name.",
    },
    {
      regex: String.raw`(?:^|/)(?:apps/desktop|src-tauri)(?:/|$)|^(?:\.\./)+(?:app|showcase)(?:/|$)`,
      message: "The shared package may not import a frame (apps/desktop, its views or its shell).",
    },
    {
      regex: String.raw`^\./\.\.|(?:^|/)(?!\.\.(?:/|$))[^/]+/\.\.(?:/|$)`,
      message: 'Write the import\'s path without "./.." or "<folder>/..".',
    },
  ],
};

// Zones. A view is a folder of features/, read here so that a new view joins
// the zones without touching this file. The panel and the welcome stay in the
// Mac's frame: a shared view may not name them. Each block repeats the shared
// patterns: for a file, the last block naming a rule decides it.
const views = readdirSync(`${import.meta.dirname}/features`, { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name);
const frameViews = ["call-panel", "onboarding"];
const UP = String.raw`^(?:\.\./)+(?:features/)?`;

// These modules belong to the calendar and rich editor views. Their consumers
// use the same calendar conventions and editing surface across screens.
export const PHOTO = [
  "calendar/date", // Briefing formats local dates and recurrences with Calendar's helpers.
  "editor/MarkdownEditor", // Assistant, Notes and Settings mount the same editor.
  "editor/menus", // Notes prepares the editor's person and link suggestions.
];

const testFiles = ["**/*.test.{ts,tsx}", "**/test-*.{ts,tsx}", "**/__fixtures__/**"];

function viewZone(view) {
  const others = views.filter((other) => other !== view);
  const patterns = [
    ...boundaries.patterns,
    {
      regex: `(?!${UP}(?:${PHOTO.join("|")})$)${UP}(?:${others.join("|")})/(?!index$).+`,
      message: "A view may use another view only through its entry (features/<view>).",
    },
    {
      regex: `${UP}(?:${frameViews.join("|")})(?:/|$)`,
      message: "A shared view may not import the floating panel or the welcome.",
    },
  ];
  return {
    files: [`features/${view}/**/*.{ts,tsx}`],
    ignores: testFiles,
    linterOptions: { noInlineConfig: true },
    rules: { "no-restricted-imports": ["error", { patterns }] },
  };
}

// What the views stand on may not depend on them. The copy's tests are the
// exception: they mount real screens to read their words.
const belowViewsZone = {
  files: ["state", "design", "bridge", "shell", "i18n", "shared"].map(
    (folder) => `${folder}/**/*.{ts,tsx}`,
  ),
  ignores: ["i18n/**/*.test.{ts,tsx}"],
  linterOptions: { noInlineConfig: true },
  rules: {
    "no-restricted-imports": [
      "error",
      {
        patterns: [
          ...boundaries.patterns,
          {
            regex: String.raw`^(?:\.\./)+features(?:/|$)`,
            message: "Modules below the views may not import a view.",
          },
        ],
      },
    ],
  },
};

const root = import.meta.dirname;
const graphs = new WeakMap();

function onlyTypes(named) {
  return (
    named !== undefined &&
    (ts.isNamedImports(named) || ts.isNamedExports(named)) &&
    named.elements.length > 0 &&
    named.elements.every((item) => item.isTypeOnly)
  );
}

function runtimeSpecifier(node) {
  if (ts.isImportDeclaration(node)) {
    const clause = node.importClause;
    if (clause?.isTypeOnly || (!clause?.name && onlyTypes(clause?.namedBindings))) return;
    return node.moduleSpecifier;
  }
  if (ts.isExportDeclaration(node)) {
    if (node.isTypeOnly || onlyTypes(node.exportClause)) return;
    return node.moduleSpecifier;
  }
  if (
    ts.isImportEqualsDeclaration(node) &&
    !node.isTypeOnly &&
    ts.isExternalModuleReference(node.moduleReference)
  ) {
    return node.moduleReference.expression;
  }
  if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
    return node.arguments[0];
  }
}

function importsOf(program) {
  const edges = new Map();
  const options = program.getCompilerOptions();
  const resolutions = ts.createModuleResolutionCache(root, (name) => name, options);
  return (file) => {
    const previous = edges.get(file);
    if (previous !== undefined) return previous;
    const imports = [];
    edges.set(file, imports);
    const source = program.getSourceFile(file);
    if (source === undefined || source.isDeclarationFile) return imports;

    function visit(node) {
      const specifier = runtimeSpecifier(node);
      if (specifier !== undefined && ts.isStringLiteralLike(specifier)) {
        const { resolvedModule } = ts.resolveModuleName(
          specifier.text,
          file,
          options,
          ts.sys,
          resolutions,
        );
        const target = resolvedModule?.resolvedFileName;
        if (target?.startsWith(root + sep) && !resolvedModule.isExternalLibraryImport) {
          imports.push({ target, node: specifier });
        }
      }
      ts.forEachChild(node, visit);
    }

    visit(source);
    return imports;
  };
}

function cycleFrom(start, importsOf) {
  const seen = new Set();
  function visit(file) {
    seen.add(file);
    for (const edge of importsOf(file)) {
      if (edge.target === start) return [edge];
      if (seen.has(edge.target)) continue;
      const rest = visit(edge.target);
      if (rest !== undefined) return [edge, ...rest];
    }
  }
  return visit(start);
}

const noImportCycles = {
  meta: {
    schema: [],
    messages: { cycle: "Import cycle: {{path}}" },
  },
  create(context) {
    return {
      Program(node) {
        const { program, esTreeNodeToTSNodeMap } = context.sourceCode.parserServices;
        const source = esTreeNodeToTSNodeMap.get(node);
        let imports = graphs.get(program);
        if (imports === undefined) {
          imports = importsOf(program);
          graphs.set(program, imports);
        }
        const file = resolve(source.fileName);
        const cycle = cycleFrom(file, imports);
        if (cycle === undefined) return;
        const specifier = cycle[0].node;
        const location = (offset) => {
          const { line, character } = source.getLineAndCharacterOfPosition(offset);
          return { line: line + 1, column: character };
        };
        context.report({
          loc: { start: location(specifier.getStart(source)), end: location(specifier.getEnd()) },
          messageId: "cycle",
          data: {
            path: [file, ...cycle.map(({ target }) => target)]
              .map((path) => relative(root, path))
              .join(" → "),
          },
        });
      },
    };
  },
};

export default tseslint.config(
  { ignores: ["node_modules", "bridge/generated"] },
  eslint.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    plugins: { orbit: { rules: { "no-import-cycles": noImportCycles } } },
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
      globals: {
        document: "readonly",
        navigator: "readonly",
        window: "readonly",
        structuredClone: "readonly",
        setTimeout: "readonly",
      },
    },
    linterOptions: { noInlineConfig: true },
    rules: {
      ...sourceRules,
      "no-restricted-imports": ["error", boundaries],
      "orbit/no-import-cycles": "error",
    },
  },
  {
    files: ["**/*.test.{ts,tsx}"],
    rules: {
      "max-lines": "off",
      "max-lines-per-function": "off",
    },
  },
  ...views.map(viewZone),
  belowViewsZone,
  {
    files: ["features/**/*.{ts,tsx}", "state/**/*.{ts,tsx}", "shared/**/*.{ts,tsx}"],
    rules: {
      "@typescript-eslint/switch-exhaustiveness-check": "error",
      "@typescript-eslint/strict-boolean-expressions": "error",
    },
  },
);
