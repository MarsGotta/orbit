import { readFileSync, readdirSync } from "node:fs";
import { createRequire, findPackageJSON } from "node:module";
import { dirname, join, resolve } from "node:path";
import { checkTheme } from "@kimen/tokens/check-theme";
import { expect, it } from "vitest";

const require = createRequire(import.meta.url);
const read = (file: string) => readFileSync(file, "utf8");
const references = (source: string) =>
  [...source.matchAll(/var\(\s*(--ki-[\w-]+)(?=\s*[,)])/g)].map((match) => match[1]!);

function declarations(css: string) {
  const values = new Map<string, string>();
  for (const [, name, value] of css.matchAll(/(--ki-[\w-]+)\s*:\s*([^;}]+)/g)) {
    // The first declaration is the base value. Preference modes follow it.
    if (name && value && !values.has(name)) values.set(name, value.trim());
  }
  return values;
}

function productionSources(root: string) {
  return readdirSync(root, { withFileTypes: true, recursive: true })
    .filter((entry) => entry.isFile() && /\.(tsx?|css)$/.test(entry.name))
    .filter((entry) => !/(^test-|\.test\.)/.test(entry.name))
    .map((entry) => read(join(entry.parentPath, entry.name)));
}

function inventory() {
  const sources = [
    ...productionSources(import.meta.dirname),
    ...productionSources(resolve(import.meta.dirname, "../features")),
    ...productionSources(resolve(import.meta.dirname, "../../../apps/desktop/src")),
  ];
  const tags = new Set<string>();
  const sheets = new Set<string>();
  for (const source of sources) {
    for (const [, tag] of source.matchAll(/@kimen\/(?:react|elements)\/(ki-[\w-]+)/g))
      tags.add(tag!);
    for (const [, sheet] of source.matchAll(/["']@kimen\/tokens\/css\/([\w-]+)["']/g))
      sheets.add(sheet!);
  }
  const modules = new Map<string, string>();
  function visit(file: string) {
    if (modules.has(file)) return;
    const source = read(file);
    modules.set(file, source);
    for (const [, relative] of source.matchAll(/["'](\.\/[\w.-]+\.js)["']/g)) {
      visit(resolve(dirname(file), relative!));
    }
  }

  const elements = dirname(findPackageJSON("@kimen/elements", import.meta.url)!);
  for (const tag of tags) visit(join(elements, "dist/components", `${tag}.js`));
  return { modules, sheets, tags };
}

function dependencies(names: Iterable<string>, tokens: Map<string, string>) {
  const used = new Set(names);
  for (const name of used) {
    for (const reference of references(tokens.get(name) ?? "")) used.add(reference);
  }
  return used;
}

it("resolves the tokens read by Orbit's Kimen elements and owns their palette roles", () => {
  const { modules, sheets, tags } = inventory();
  const css = read(join(import.meta.dirname, "kimen-theme.css"));
  const theme = declarations(css);
  const tokenSheets = [...sheets].map(
    (sheet) => [sheet, declarations(read(require.resolve(`@kimen/tokens/css/${sheet}`)))] as const,
  );
  const shipped = new Map(tokenSheets.flatMap(([, tokens]) => [...tokens]));
  const reads = [...modules.values()].flatMap(references);
  const internal = new Set(
    [...modules.values()].flatMap((source) => [...declarations(source).keys()]),
  );
  // Tag sheets also expose tokens whose names are assembled at runtime, e.g.
  // the chart series and the button's variant/state matrix.
  const tagTokens = tokenSheets
    .filter(([sheet]) => sheet.startsWith("ki-"))
    .flatMap(([, tokens]) => [...tokens.keys()]);
  const used = dependencies([...reads, ...tagTokens], new Map([...shipped, ...theme]));
  expect(tags.size).toBeGreaterThan(0);
  expect(reads.length).toBeGreaterThan(0);
  expect(
    [...used]
      .filter((name) => !theme.has(name) && !shipped.has(name) && !internal.has(name))
      .sort(),
  ).toEqual([]);

  const appearance =
    /^--ki-(?:surface-|text-|outline-|state-layer-|focus-ring-color$|color-chart-|typography-family-)/;
  const missing = [...used].filter((name) => {
    const value = shipped.get(name);
    if (!appearance.test(name) || theme.has(name) || !value) return false;
    // Keep Kimen's derived aliases, transparent paint and structural widths.
    const aliases = references(value);
    return aliases.length === 0
      ? value !== "none"
      : aliases.some((alias) => !appearance.test(alias) && !/transparent|size-border/.test(alias));
  });
  expect(missing.sort(), "appearance roles still carrying the stock Kimen palette").toEqual([]);
  expect([...theme.keys()].filter((name) => !used.has(name)).sort(), "unread theme tokens").toEqual(
    [],
  );
  expect(checkTheme(css).filter(({ severity }) => severity === "error")).toEqual([]);
});
