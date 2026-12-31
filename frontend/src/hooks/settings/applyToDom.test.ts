import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { contrastRatio, type Rgb } from "../../utils/contrast";
import { applyTheme } from "./applyToDom";

/** The root element's inline variables and data attributes. */
const vars = new Map<string, string>();
let dataset: Record<string, string> = {};

beforeEach(() => {
  vars.clear();
  dataset = {};
  vi.stubGlobal("document", {
    documentElement: {
      dataset,
      style: {
        setProperty: (name: string, value: string) => vars.set(name, value),
        removeProperty: (name: string) => vars.delete(name),
      },
      setAttribute: () => undefined,
      removeAttribute: () => undefined,
    },
    querySelector: () => null,
  });
  vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "" }));
});
afterEach(() => vi.unstubAllGlobals());

const custom = (background: string, accent = "#22d3ee") =>
  applyTheme("custom", { background, accent });
const rgb = (name: string) => vars.get(name)!.split(" ").map(Number) as Rgb;
const SURFACES = ["--ink-950", "--ink-900", "--ink-800", "--ink-700"];

/** What #2b1b4d with accent #f472b6 gave before light backgrounds were told apart. */
const DARK = {
  "--text-muted": "204 200 212",
  "--accent-text": "251 206 229",
  "--danger": "252 193 193",
  "--warning": "251 197 56",
  "--success": "115 225 185",
  "--ink-950": "43 27 77",
  "--ink-900": "60 45 91",
  "--ink-800": "73 59 102",
  "--ink-700": "90 77 116",
  "--ink-600": "117 107 139",
  "--accent": "244 114 182",
  "--accent-soft": "248 163 208",
  "--accent-deep": "183 86 137",
  "--on-accent": "43 27 77",
};

describe("a custom theme", () => {
  it.each(["#ffffff", "#f5e6c8", "#ffd1dc", "#c0c0c0", "#8c8c8c", "#767676"])(
    "has readable dark text on the light background %s",
    (background) => {
      custom(background);
      expect(dataset).toHaveProperty("customLight");
      for (const text of ["--text-strong", "--text-muted", "--accent-text"])
        for (const surface of SURFACES)
          expect(
            contrastRatio(rgb(text), rgb(surface)),
            `${text} on ${surface}`
          ).toBeGreaterThanOrEqual(4.5);
    }
  );

  it("draws edges on a light page", () => {
    custom("#ffffff");
    expect(rgb("--ink-700")).toEqual([224, 224, 224]);
    expect(contrastRatio(rgb("--ink-600"), rgb("--ink-950"))).toBeGreaterThan(
      2
    );
  });

  it("keeps the colors a dark background always had", () => {
    custom("#2b1b4d", "#f472b6");
    expect(dataset).not.toHaveProperty("customLight");
    expect(Object.fromEntries(vars)).toEqual(DARK);
    // The last greys on which light text reads better.
    custom("#757575");
    expect(dataset).not.toHaveProperty("customLight");
    expect(vars.has("--text-strong")).toBe(false);
  });

  it("leaves nothing behind for the next theme", () => {
    custom("#ffffff");
    custom("#2b1b4d", "#f472b6");
    expect(Object.fromEntries(vars)).toEqual(DARK);
    custom("#ffffff");
    applyTheme("light");
    expect(vars.size).toBe(0);
    expect(dataset).not.toHaveProperty("customLight");
  });
});
