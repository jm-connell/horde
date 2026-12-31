import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { contrastRatio, type Rgb } from "../utils/contrast";
import { canRefract, refractionMap } from "./liquidGlass";

/** [R, G, A] of the map pixel at (x, y). */
function at(map: Uint8ClampedArray, width: number, x: number, y: number) {
  const i = (y * width + x) * 4;
  return [map[i], map[i + 1], map[i + 3]];
}

describe("refractionMap", () => {
  // A 100 x 40 pill: corner radius 20, rim 10.
  const map = refractionMap(100, 40, 20, 10);

  it("leaves the flat middle and the outside of the pill alone", () => {
    expect(at(map, 100, 50, 20)).toEqual([128, 128, 255]);
    // The corner of the box is outside the rounded end: no bend, and opaque
    // (a canvas would turn a transparent pixel black, a full bend).
    expect(at(map, 100, 0, 0)).toEqual([128, 128, 255]);
  });

  it("pulls the rim toward the centre", () => {
    const [, topG] = at(map, 100, 50, 0);
    const [, bottomG] = at(map, 100, 50, 39);
    const [leftR] = at(map, 100, 0, 20);
    const [rightR] = at(map, 100, 99, 20);
    // The top edge shows what is below it, the left edge what is right of it.
    expect(topG).toBeGreaterThan(128);
    expect(bottomG).toBeLessThan(128);
    expect(leftR).toBeGreaterThan(128);
    expect(rightR).toBeLessThan(128);
  });

  it("bends a rounded end along its radius", () => {
    // 45° into the top-left arc (centre 20,20): both axes, equally.
    const [r, g] = at(map, 100, 7, 7);
    expect(r).toBeGreaterThan(128);
    expect(Math.abs(r - g)).toBeLessThanOrEqual(1);
  });
});

describe("refractionMap of a box wider and taller than its rim", () => {
  // 100 x 100, radius 10, rim 10: the middle is skipped, row by row.
  const map = refractionMap(100, 100, 10, 10);

  it("bends both sides of a middle row and leaves its middle alone", () => {
    const [leftR] = at(map, 100, 0, 50);
    const [rightR] = at(map, 100, 99, 50);
    expect(leftR).toBeGreaterThan(128);
    expect(rightR).toBeLessThan(128);
    expect(at(map, 100, 50, 50)).toEqual([128, 128, 255]);
    expect(at(map, 100, 11, 50)).toEqual([128, 128, 255]);
    expect(at(map, 100, 88, 50)).toEqual([128, 128, 255]);
  });
});

describe("refractionMap on some edges", () => {
  // A 100 x 40 bar along the top of the screen bends only at its bottom.
  const map = refractionMap(100, 40, 0, 10, ["bottom"]);

  it("bends only the chosen side", () => {
    const [, bottomG] = at(map, 100, 0, 39);
    expect(bottomG).toBeLessThan(128);
    expect(at(map, 100, 50, 0)).toEqual([128, 128, 255]);
    expect(at(map, 100, 0, 20)).toEqual([128, 128, 255]);
    expect(at(map, 100, 99, 20)).toEqual([128, 128, 255]);
  });
});

describe("canRefract", () => {
  afterEach(() => vi.unstubAllGlobals());
  const browser = (userAgent: string, uaData = false, svgBackdrop = true) => {
    vi.stubGlobal(
      "navigator",
      uaData ? { userAgent, userAgentData: {} } : { userAgent }
    );
    vi.stubGlobal("CSS", { supports: () => svgBackdrop });
  };
  const chrome =
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36";

  it("bends in Chromium, also over plain HTTP, which has no userAgentData", () => {
    browser(chrome);
    expect(canRefract()).toBe(true);
    browser(chrome, true);
    expect(canRefract()).toBe(true);
    browser(`${chrome} Edg/146.0.0.0`);
    expect(canRefract()).toBe(true);
  });

  it("frosts in Safari, every iPhone browser and Firefox", () => {
    browser(
      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
    );
    expect(canRefract()).toBe(false);
    browser(
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/146.0.0.0 Mobile/15E148 Safari/604.1"
    );
    expect(canRefract()).toBe(false);
    browser(
      "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0"
    );
    expect(canRefract()).toBe(false);
  });

  it("frosts where a backdrop-filter cannot hold an SVG filter", () => {
    browser(chrome, true, false);
    expect(canRefract()).toBe(false);
  });
});

describe("glass contrast", () => {
  const css = readFileSync(new URL("../index.css", import.meta.url), "utf8");
  /** The alpha of `rgb(var(--ink-900) / a)` in the first rule for `selector`. */
  const tint = (selector: string) => {
    const at = css.indexOf(`${selector} {`);
    const rule = css.slice(at, css.indexOf("}", at));
    return Number(/rgb\(var\(--ink-900\) \/ ([\d.]+)\)/.exec(rule)![1]);
  };
  /** The white sheen at the top of the glass (strongest there). */
  const sheen = () => {
    const at = css.indexOf(".liquid-glass {");
    const rule = css.slice(at, css.indexOf("}", at));
    return Number(
      /rgb\(255 255 255 \/ ([\d.]+)\),\s*rgb\(255 255 255 \/ 0\)/.exec(rule)![1]
    );
  };
  /** Every built-in theme's `--ink-900` and `--ink-800`, by name. */
  const themes = [
    ...css.matchAll(/(?:\[data-theme="(\w+)"\]|:root) \{([^}]*)\}/g),
  ]
    .map(([, name, body]) => {
      const ink = (step: number) =>
        new RegExp(`--ink-${step}:\\s*(\\d+) (\\d+) (\\d+);`)
          .exec(body)
          ?.slice(1)
          .map(Number) as Rgb | undefined;
      const [glass, card] = [ink(900), ink(800)];
      return glass && card ? ([name ?? "default", glass, card] as const) : null;
    })
    .filter((t) => t !== null);
  const over = (top: Rgb, alpha: number, under: Rgb) =>
    top.map((c, i) => c * alpha + under[i] * (1 - alpha)) as Rgb;
  const white: Rgb = [255, 255, 255];
  const black: Rgb = [0, 0, 0];
  /** The worst contrast of `text` on this glass over a white or black page. */
  const worst = (ink: Rgb, alpha: number, text: Rgb) =>
    Math.min(
      ...[white, black].map((page) =>
        contrastRatio(text, over(white, sheen(), over(ink, alpha, page)))
      )
    );
  // gray-300 on dark themes; the light themes remap it to near black.
  const textOn = (ink: Rgb): Rgb =>
    contrastRatio(ink, black) > contrastRatio(ink, white)
      ? [26, 26, 26]
      : [209, 213, 219];
  // Nord's mid-tone surfaces are lighter than glass this clear allows.
  const checked = themes.filter(([name]) => name !== "nord");

  it("covers the themes", () => {
    expect(checked.map(([name]) => name)).toEqual(
      expect.arrayContaining(["default", "oled", "light"])
    );
  });

  it("keeps text on the legible glass at 4.5:1 over any backdrop", () => {
    for (const [name, ink] of checked) {
      expect(
        worst(ink, tint(".liquid-glass-legible"), textOn(ink)),
        name
      ).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("keeps text on the cards of the clearer glass at 4.5:1", () => {
    const alpha = tint(".liquid-glass-clear");
    for (const [name, ink, card] of checked)
      for (const page of [white, black]) {
        const glass = over(white, sheen(), over(ink, alpha, page));
        expect(
          contrastRatio(textOn(ink), over(card, 0.5, glass)),
          name
        ).toBeGreaterThanOrEqual(4.5);
      }
  });

  it("keeps the tab bar's icons on the clear glass at 3:1", () => {
    for (const [name, ink] of checked) {
      expect(
        worst(ink, tint(".liquid-glass"), textOn(ink)),
        name
      ).toBeGreaterThanOrEqual(3);
    }
  });
});
