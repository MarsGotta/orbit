import { shadowScreen } from "orbit-ui/test-shadow-screen";
import { chooseOption, selectValue } from "orbit-ui/design/Select.test-utils";
import { act, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CopyProvider, useCopy } from "orbit-ui/i18n/CopyProvider";
import { getCopy } from "orbit-ui/i18n";
import { NoticeBanner } from "../app/NoticeBanner";
import { receive } from "orbit-ui/state/interceptor";
import { LanguageSetting } from "orbit-ui/features/settings/LanguageSetting";

function ReadCopy() {
  const copy = useCopy();
  return <p>{copy.shell.ask}</p>;
}

it("follows system language changes in mounted components and the plain getter", async () => {
  let preferred = ["es-ES"];
  vi.spyOn(navigator, "languages", "get").mockImplementation(() => preferred);
  render(
    <CopyProvider name="Atlas">
      <ReadCopy />
    </CopyProvider>,
  );
  expect(screen.getByText("Preguntar a Atlas")).toBeTruthy();
  preferred = ["fr-FR", "en-GB"];
  await act(async () => window.dispatchEvent(new Event("languagechange")));
  expect(screen.getByText("Ask Atlas")).toBeTruthy();
  expect(getCopy().shell.ask).toBe("Ask Atlas");
  expect(document.documentElement.lang).toBe("en");
});

it("keeps Spanish when the daemon refuses a language save", async () => {
  const send = vi.fn(async () => false);
  render(
    <CopyProvider choice="es">
      <LanguageSetting send={send} />
      <ReadCopy />
    </CopyProvider>,
  );
  const language = await shadowScreen.findByRole("combobox", { name: "Idioma" });
  await chooseOption(language, "English");
  expect(send).toHaveBeenCalledWith({ command: "language_set", language: "en" });
  expect(screen.getByText("Preguntar a Deimos")).toBeTruthy();
  expect(selectValue(language)).toBe("es");
});

it("rewords an existing notice and its action without receiving it again", () => {
  const notice = receive([], {
    kind: "refusal",
    op: "language-fixture",
    refusal: { code: "not_paired", retry: "never" },
  });
  const props = {
    messages: notice.messages,
    onAction: vi.fn(),
    onDismiss: vi.fn(),
    onRetry: vi.fn(),
  };
  const view = render(
    <CopyProvider choice="es">
      <NoticeBanner {...props} />
    </CopyProvider>,
  );
  expect(view.container.textContent).toContain("emparej");
  view.rerender(
    <CopyProvider choice="en">
      <NoticeBanner {...props} />
    </CopyProvider>,
  );
  expect(view.container.textContent?.toLowerCase()).toContain("pair");
  expect(view.container.textContent).not.toContain("emparej");
  expect(props.onAction).not.toHaveBeenCalled();
});

it("accepts later daemon language changes after acknowledging a local choice", async () => {
  const send = vi.fn(async () => true);
  const content = (choice: "en" | "es") => (
    <CopyProvider choice={choice} name="Atlas">
      <LanguageSetting send={send} />
      <ReadCopy />
    </CopyProvider>
  );
  const view = render(content("en"));
  await chooseOption(await shadowScreen.findByRole("combobox", { name: "Language" }), "Español");
  expect(await screen.findByText("Preguntar a Atlas")).toBeTruthy();
  view.rerender(content("es"));
  view.rerender(content("en"));
  expect(screen.getByText("Ask Atlas")).toBeTruthy();
});
