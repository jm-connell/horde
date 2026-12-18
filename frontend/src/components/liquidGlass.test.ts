import { describe, expect, it } from "vitest";
import { refractionMap, rimBend } from "./liquidGlass";

/** [R, G, A] of the map pixel at (x, y). */
function at(map: Uint8ClampedArray, width: number, x: number, y: number) {
  const i = (y * width + x) * 4;
  return [map[i], map[i + 1], map[i + 3]];
}

describe("rimBend", () => {
  it("bends most at the edge and not at all past the rim", () => {
    expect(rimBend(0, 10)).toBe(1);
    expect(rimBend(10, 10)).toBe(0);
    expect(rimBend(25, 10)).toBe(0);
    expect(rimBend(2, 10)).toBeGreaterThan(rimBend(6, 10));
  });
});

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
