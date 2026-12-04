import { KiSkeleton } from "@kimen/react/ki-skeleton";
import { KiSpinner } from "@kimen/react/ki-spinner";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Switch } from "./Switch";
import { Skeleton } from "./Skeleton";
import { Loading } from "./Spinner";
import { chooseTheme, followTheme } from "./theme";
import { CONTROL_AA, contrastPairs, TEXT_AA } from "./test-kimen-contrast";
import "@kimen/tokens/css/ki-badge";
import "@kimen/tokens/css/ki-button";
import "@kimen/tokens/css/ki-chart";
import "@kimen/tokens/css/ki-checkbox";
import "@kimen/tokens/css/ki-code-block";
import "@kimen/tokens/css/ki-input";
import "@kimen/tokens/css/ki-number-input";
import "@kimen/tokens/css/ki-radio";
import "@kimen/tokens/css/ki-segmented-control";
import "@kimen/tokens/css/ki-select";
import "@kimen/tokens/css/ki-textarea";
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

type Rgba = [number, number, number, number];

function paint(probe: HTMLElement, token: string): Rgba {
  expect(getComputedStyle(probe).getPropertyValue(`--ki-${token}`).trim(), token).not.toBe("");
  probe.style.color = `var(--ki-${token})`;
  return readColor(getComputedStyle(probe).color);
}

function readColor(value: string): Rgba {
  const srgb = value.startsWith("color(srgb ");
  const channels = value
    .slice(value.indexOf("(") + (srgb ? "srgb ".length + 1 : 1), -1)
    .split(/[ ,/]+/)
    .map(Number);
  const [red, green, blue, alpha = 1] = channels;
  expect(channels.length, value).toBeGreaterThanOrEqual(3);
  const divisor = srgb ? 1 : 255;
  return [red! / divisor, green! / divisor, blue! / divisor, alpha];
}

function over([r, g, b, alpha]: Rgba, [red, green, blue]: Rgba): Rgba {
  return [
    r * alpha + red * (1 - alpha),
    g * alpha + green * (1 - alpha),
    b * alpha + blue * (1 - alpha),
    1,
  ];
}

function luminance([r, g, b]: Rgba): number {
  const linear = (channel: number) =>
    channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}

function ratio(foreground: Rgba, canvas: Rgba): number {
  const a = luminance(over(foreground, canvas));
  const b = luminance(canvas);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

it("rejects ratios below AA even when their display value rounds up", () => {
  const white = readColor("rgb(255, 255, 255)");
  expect(ratio(readColor("rgb(119, 119, 115)"), white)).toBeLessThan(TEXT_AA);
  expect(ratio(readColor("rgb(149, 149, 149)"), white)).toBeLessThan(CONTROL_AA);
});

it.each(["system", "light", "dark"] as const)(
  "meets AA for the Kimen palette in %s",
  async (choice) => {
    chooseTheme(choice);
    const scheme =
      choice === "system"
        ? matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light"
        : choice;
    expect(getComputedStyle(document.documentElement).colorScheme).toBe(scheme);
    const { container } = render(
      <Switch checked={false} label="Archive drafts" onCheckedChange={() => {}} />,
    );
    const host = container.querySelector("ki-switch")!;
    const track = () => partStyle(host, "track", "background-color");
    await expect.poll(track).toBeTruthy();
    const probe = document.createElement("span");
    document.body.append(probe);
    try {
      const base = paint(probe, "surface-s2");
      const failures = contrastPairs.flatMap(([foreground, background, minimum, underlay]) => {
        const canvas = over(paint(probe, background), underlay ? paint(probe, underlay) : base);
        const contrast = ratio(paint(probe, foreground), canvas);
        const context = underlay ? ` over ${underlay}` : "";
        return contrast >= minimum
          ? []
          : [`${foreground} on ${background}${context}: ${contrast} < ${minimum}`];
      });
      const trackContrast = ratio(readColor(track()!), base);
      if (trackContrast < CONTROL_AA)
        failures.push(`Orbit switch off track on surface-s2: ${trackContrast} < ${CONTROL_AA}`);
      expect(failures, choice).toEqual([]);
    } finally {
      probe.remove();
    }
  },
);
