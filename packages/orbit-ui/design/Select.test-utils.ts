import { fireEvent, waitFor, within } from "@testing-library/react";
// Kimen's select reads its open state back from `:popover-open`, which jsdom lacks.
import "./test-overlay-dom";

export function selectValue(trigger: HTMLElement): string {
  return ((trigger.getRootNode() as ShadowRoot).host as HTMLElement & { value: string }).value;
}

export async function selectOptions(trigger: HTMLElement): Promise<HTMLElement[]> {
  const root = trigger.getRootNode() as ShadowRoot;
  const list = root.getElementById(trigger.getAttribute("aria-controls") ?? "");
  if (!list) throw new Error("The select trigger does not control a listbox");
  // jsdom has no layout. The live Kimen list scrolls its highlighted option.
  const options = await within(list).findAllByRole("option", { hidden: true });
  for (const option of options) {
    if (!option.scrollIntoView) option.scrollIntoView = () => undefined;
  }
  if (list.hidden) fireEvent.click(trigger);
  await waitFor(() => {
    if (list.hidden) throw new Error("The select listbox is closed");
  });
  return within(list).getAllByRole("option");
}

export async function chooseOption(trigger: HTMLElement, label: string) {
  const options = await selectOptions(trigger);
  const option = options.find((item) => item.textContent === label);
  if (!option) throw new Error(`The select did not offer "${label}"`);
  fireEvent.click(option);
}
