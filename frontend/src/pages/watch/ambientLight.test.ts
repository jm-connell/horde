import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contrastRatio, type Rgb } from "../../utils/contrast";
import {
  AMBIENT_BRIGHTNESS,
  AMBIENT_OPACITY,
  isLightInk,
} from "./ambientLight";

describe("isLightInk", () => {
  it("tells the light themes from the dark ones", () => {
    expect(isLightInk("250 250 250")).toBe(true); // light
    expect(isLightInk(" 245 240 232 ")).toBe(true); // mocha
    expect(isLightInk("8 9 12")).toBe(false); // default
    expect(isLightInk("36 41 51")).toBe(false); // slate
  });

  it("splits custom colors where dark text starts to read better", () => {
    expect(isLightInk("160 160 160")).toBe(true);
    expect(isLightInk("100 100 100")).toBe(false);
  });

  it("treats a missing or garbled value as dark", () => {
    expect(isLightInk("")).toBe(false);
    expect(isLightInk("#fafafa")).toBe(false);
    expect(isLightInk("250 250")).toBe(false);
  });
});

/** An "r g b" custom property of the default theme (`:root` in index.css). */
function rootRgb(css: string, name: string): Rgb {
  const root = /:root\s*\{([^}]*)\}/.exec(css)![1];
  const m = new RegExp(`${name}:\\s*(\\d+) (\\d+) (\\d+);`).exec(root)!;
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

/** A `#rrggbb` theme color from index.css. */
function hexColor(css: string, name: string): Rgb {
  const m = new RegExp(`${name}:\\s*#(\\w{2})(\\w{2})(\\w{2});`).exec(css)!;
  return [m[1], m[2], m[3]].map((h) => parseInt(h, 16)) as Rgb;
}

describe("the ambient light", () => {
  const css = readFileSync(new URL("../../index.css", import.meta.url), "utf8");
  const page = rootRgb(css, "--ink-950");
  // The brightest frame there is, as lit around the player: dimmed by the
  // brightness cap, then laid over the page at the light's opacity.
  const lit = page.map(
    (p) =>
      255 * AMBIENT_BRIGHTNESS * AMBIENT_OPACITY + p * (1 - AMBIENT_OPACITY)
  ) as Rgb;

  it("keeps the text under the theater player readable over a white frame", () => {
    expect(
      contrastRatio(rootRgb(css, "--text-muted"), lit)
    ).toBeGreaterThanOrEqual(3);
    for (const body of ["--color-gray-100", "--color-gray-300"]) {
      expect(contrastRatio(hexColor(css, body), lit)).toBeGreaterThanOrEqual(
        4.5
      );
    }
  });
});
