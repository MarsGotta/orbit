import assert from "node:assert/strict";
import process from "node:process";
import { TextEncoder } from "node:util";
import { JSDOM } from "jsdom";

const [source, kind] = process.argv.slice(1);
const { window } = new JSDOM("<main></main>", { runScripts: "outside-only" });
window.TextEncoder = TextEncoder;
window.HTMLElement.prototype.getClientRects = () => [new window.DOMRect(0, 0, 100, 30)];

const fixtures = {
  button: ["button", "Save draft", "AXButton", "<button><slot></slot></button>"],
  icon_button: ["button", "Copy draft", "AXButton", '<button aria-label="Copy draft"></button>'],
  checkbox: [
    "checkbox",
    "File draft",
    "AXCheckBox",
    '<label><input type="checkbox"><slot></slot></label>',
  ],
  switch: [
    "switch",
    "Keep draft",
    "AXCheckBox",
    '<input role="switch" type="checkbox" aria-label="Keep draft">',
  ],
};
const [role, name, axRole, markup] = fixtures[kind];
const host = window.document.createElement("test-control");
host.textContent = name;
const shadow = host.attachShadow({ mode: "open" });
shadow.innerHTML = markup;
window.document.querySelector("main").append(host);
const control = shadow.querySelector("button, input");
let clicks = 0;
control.addEventListener("click", () => clicks++);

const bridge = window.eval(source);
const run = (request) => bridge({ deadline: Infinity, max_reply_bytes: 4096, ...request });
function read() {
  const tree = run({ command: "read", query: name });
  assert.equal(tree.ok, true);
  const matches = tree.elements.filter((element) => element.role === role && element.name === name);
  assert.equal(matches.length, 1, JSON.stringify(tree));
  const [row] = matches;
  assert.equal(row.ax_role, axRole);
  assert.ok(tree.tree_markdown.includes(`[${row.index}] ${axRole} "${name}"`));
  return row;
}

const before = read();
const press = run({ command: "press", role, name, target: before.target });
assert.deepEqual({ ...press }, { ok: true, count: 1 });
assert.equal(clicks, 1);
const after = read();
assert.deepEqual(after.target, before.target);
if (control instanceof window.HTMLInputElement) {
  assert.equal(before.checked, false);
  assert.equal(after.checked, true);
}
window.close();
