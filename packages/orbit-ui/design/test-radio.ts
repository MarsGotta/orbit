import { fireEvent } from "@testing-library/react";

/** jsdom keeps a radio's native input event inside its shadow. WebKit composes it. */
export function clickRadio(radio: HTMLInputElement) {
  if (!radio.checked && !radio.disabled) {
    radio.addEventListener(
      "input",
      (event) => {
        if (!event.composed) fireEvent.input(radio, { composed: true });
      },
      { once: true },
    );
  }
  fireEvent.click(radio);
}
