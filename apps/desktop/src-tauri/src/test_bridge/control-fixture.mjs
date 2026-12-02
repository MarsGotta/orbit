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
function choicesRoundTrip() {
  const document = window.document;
  const host = document.createElement(kind === "radio" ? "test-choices" : "ki-select");
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML =
    kind === "radio"
      ? '<div role="radiogroup" aria-label="Calendar view"><slot></slot></div>'
      : '<label for="trigger">Output format</label><button id="trigger" role="combobox"><span part="value">Plain text</span><span aria-hidden="true">⌄</span></button><div role="listbox" hidden><div part="option" role="option" aria-selected="true">Plain text</div><div part="option" role="option" aria-selected="false">Markdown</div></div>';
  document.querySelector("main").append(host);
  const bridge = window.eval(source);
  const run = (request) => bridge({ deadline: Infinity, max_reply_bytes: 4096, ...request });
  const read = () => run({ command: "read" });
  const row = (role, name) =>
    read().elements.find((entry) => entry.role === role && entry.name === name);
  const press = ({ role, name, target }) =>
    assert.deepEqual({ ...run({ command: "press", role, name, target }) }, { ok: true, count: 1 });
  if (kind === "radio") {
    const child = document.createElement("test-segment");
    host.append(child);
    const inner = child.attachShadow({ mode: "open" });
    inner.innerHTML = '<button role="radio" aria-checked="false">Week</button>';
    const button = inner.firstElementChild;
    button.addEventListener("click", () => button.setAttribute("aria-checked", "true"));
    assert.equal(row("radiogroup", "Calendar view").name, "Calendar view");
    const week = row("radio", "Week");
    assert.equal(week.ax_role, "AXRadioButton");
    assert.equal(week.checked, false);
    press(week);
    assert.equal(row("radio", "Week").checked, true);
    return;
  }
  const trigger = shadow.querySelector("#trigger");
  const value = shadow.querySelector('[part="value"]');
  const listbox = shadow.querySelector('[role="listbox"]');
  const markdown = listbox.lastElementChild;
  listbox.remove();
  listbox.hidden = false;
  trigger.addEventListener("click", () => shadow.append(listbox));
  markdown.addEventListener("click", () => {
    value.textContent = markdown.textContent;
    listbox.remove();
  });
  const select = row("combobox", "Output format");
  assert.equal(select.ax_role, "AXPopUpButton");
  assert.equal(select.text, "Plain text");
  assert.equal(row("option", "Markdown"), undefined);
  press(select);
  const option = row("option", "Markdown");
  assert.ok(option, "the open list exposes the named option");
  assert.ok(read().tree_markdown.includes(`[${option.index}] AXMenuItem "Markdown"`));
  press(option);
  assert.equal(row("combobox", "Output format").text, "Markdown");
  assert.equal(row("option", "Markdown"), undefined);
}

if (kind in fixtures) runControl();
else choicesRoundTrip();

function runControl() {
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
    const matches = tree.elements.filter(
      (element) => element.role === role && element.name === name,
    );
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
}
window.close();
