import {
  prepareUiSpec,
  type Catalog,
  type PreflightOptions,
  type UiSpecNode,
} from "@kimen/catalog";

// Same length as ki-select, so replacing the tag preserves the payload budget.
const nativeSelectTag = "ui-select";

/** Rewrite only validated component names. Action paths and IDs stay the same. */
function withNativeSelects(node: UiSpecNode): UiSpecNode {
  return {
    ...node,
    component: node.component === "ki-select" ? nativeSelectTag : node.component,
    ...(node.slots && {
      slots: Object.fromEntries(
        Object.entries(node.slots).map(([slot, children]) => [
          slot,
          children.map((child) => (typeof child === "string" ? child : withNativeSelects(child))),
        ]),
      ),
    }),
  };
}

/** The catalog binds change and reads collect on the same host it created. */
class GeneratedSelect extends HTMLElement {
  private control?: HTMLSelectElement;

  get value() {
    return this.control?.value ?? "";
  }

  checkValidity() {
    return this.control?.checkValidity() ?? true;
  }

  reportValidity() {
    return this.control?.reportValidity() ?? true;
  }

  focus(options?: FocusOptions) {
    this.control?.focus(options);
  }

  connectedCallback() {
    if (this.control) return; // A moved surface keeps the current choice.
    const doc = this.ownerDocument;
    const label = doc.createElement("label");
    const title = this.getAttribute("label") ?? "";
    const select = doc.createElement("select");
    this.control = select;
    select.setAttribute("aria-label", title);
    select.disabled = this.hasAttribute("disabled");
    select.required = this.hasAttribute("required");
    select.name = this.getAttribute("name") ?? "";
    const hint = [this.getAttribute("label-hint"), this.getAttribute("help-text")]
      .filter(Boolean)
      .join(" ");
    if (hint) select.setAttribute("aria-description", hint);
    const options = Array.from(this.children).flatMap((child) => {
      if (child.localName !== "ki-option" || child.hasAttribute("slot")) return [];
      const option = doc.createElement("option");
      option.text = child.textContent.trim();
      option.value = child.getAttribute("value") ?? option.text;
      option.disabled = child.hasAttribute("disabled");
      return [option];
    });
    const initial = this.getAttribute("value");
    const selected = options.find((option) => option.value === initial);
    if (selected) {
      selected.selected = true;
    } else {
      const placeholder = doc.createElement("option");
      placeholder.value = "";
      placeholder.text = this.getAttribute("placeholder") ?? "";
      placeholder.disabled = true;
      placeholder.hidden = true;
      placeholder.selected = true;
      select.append(placeholder);
    }
    select.append(...options);
    const customError = this.getAttribute("custom-error")?.trim() ?? "";
    const errorText = this.getAttribute("error-text")?.trim() ?? "";
    const validate = (message: string) => {
      let missing = "";
      if (select.required && select.value === "") {
        missing = errorText;
        // A native select only treats a first empty option as its placeholder.
        // Generated select treats any empty value as missing for collect.
        if (!missing && !select.validity.valueMissing) {
          const donor = doc.createElement("select");
          donor.required = true;
          missing = donor.validationMessage;
        }
      }
      select.setCustomValidity(message || missing);
    };
    validate(customError);
    select.addEventListener("change", (event) => {
      event.stopPropagation();
      validate("");
      this.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    });
    label.append(title, select);
    this.replaceChildren(label);
  }
}

export function prepareNativeSelects(
  input: unknown,
  options: PreflightOptions & { catalog: Catalog },
) {
  // Validate the authored contract before allowing the internal adapter tag.
  const prepared = prepareUiSpec(input, options);
  if (!prepared.ok) return prepared;
  const entry = options.catalog.components["ki-select"];
  if (entry === undefined) throw new Error("Missing Orbit chat select contract");
  if (!customElements.get(nativeSelectTag)) customElements.define(nativeSelectTag, GeneratedSelect);
  const catalog: Catalog = {
    ...options.catalog,
    components: {
      ...options.catalog.components,
      [nativeSelectTag]: { ...entry, tag: nativeSelectTag },
    },
  };
  return {
    ok: true as const,
    spec: { ...prepared.spec, root: withNativeSelects(prepared.spec.root) },
    catalog,
  };
}
