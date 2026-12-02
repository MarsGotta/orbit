import { KiSkeleton } from "@kimen/react/ki-skeleton";
import { KiSpinner } from "@kimen/react/ki-spinner";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Skeleton } from "./Skeleton";
import { Loading } from "./Spinner";
import { chooseTheme, followTheme } from "./theme";
import "./tokens.css";

afterEach(() => {
  cleanup();
  chooseTheme("system");
});

function partStyle(host: Element, part: string, property: string): string | undefined {
  const element = host.shadowRoot?.querySelector(`[part="${part}"]`);
  return element ? getComputedStyle(element).getPropertyValue(property) : undefined;
}

it("repaints Kimen's shadow parts on a local choice and a change from the other window", async () => {
  const stop = followTheme();
  try {
    chooseTheme("dark");
    render(
      <>
        <KiSpinner label="Loading draft" />
        <KiSkeleton />
      </>,
    );
    const ring = document.querySelector("ki-spinner")!;
    const skeleton = document.querySelector("ki-skeleton")!;
    const indicator = () => partStyle(ring, "ring", "border-block-start-color");
    const bar = () => partStyle(skeleton, "shape", "background-color");

    await expect.poll(indicator).toBe("rgb(107, 91, 224)");
    expect(bar()).toBe("rgb(34, 34, 39)");
    expect(getComputedStyle(document.documentElement).colorScheme).toBe("dark");
    chooseTheme("light");
    expect(indicator()).toBe("rgb(91, 75, 219)");
    expect(bar()).toBe("rgb(239, 239, 241)");
    expect(getComputedStyle(document.documentElement).colorScheme).toBe("light");

    const key = "orbit.ui.theme.local";
    window.localStorage.setItem(key, "dark");
    window.dispatchEvent(new StorageEvent("storage", { key, oldValue: "light", newValue: "dark" }));
    expect(indicator()).toBe("rgb(107, 91, 224)");
    expect(bar()).toBe("rgb(34, 34, 39)");
    expect(getComputedStyle(document.documentElement).colorScheme).toBe("dark");
  } finally {
    stop();
  }
});

it("keeps the loading announcement and paints decorative placeholders at the caller's sizes", async () => {
  render(
    <div style={{ width: "200px" }}>
      <Loading size={13}>Reading the meeting notes…</Loading>
      <Skeleton widths={["60%", "40px"]} height={9} />
    </div>,
  );
  expect(screen.getByRole("status").textContent).toBe("Reading the meeting notes…");
  const spinner = document.querySelector("ki-spinner");
  expect(spinner?.getAttribute("aria-hidden")).toBe("true");
  const bars = [...document.querySelectorAll("ki-skeleton")];
  expect(bars).toHaveLength(2);
  expect(bars.every((bar) => bar.closest('[aria-hidden="true"]'))).toBe(true);
  await expect.poll(() => partStyle(spinner!, "ring", "inline-size")).toBe("13px");
  expect(partStyle(spinner!, "ring", "block-size")).toBe("13px");
  for (const [index, width] of ["120px", "40px"].entries()) {
    await expect.poll(() => partStyle(bars[index]!, "shape", "inline-size")).toBe(width);
    expect(partStyle(bars[index]!, "shape", "block-size")).toBe("9px");
  }
});
