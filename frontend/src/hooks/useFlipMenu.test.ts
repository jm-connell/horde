import { describe, expect, it } from "vitest";
import { flipMenuFixedStyle, openMenuSide } from "./useFlipMenu";

const rect = {
  top: 100,
  bottom: 140,
  left: 50,
  right: 250,
  width: 200,
};

describe("flipMenuFixedStyle", () => {
  const viewport = { width: 800, height: 600 };

  it("opens below and left-aligns to the trigger", () => {
    expect(flipMenuFixedStyle(rect, "down", "left", viewport)).toEqual({
      minWidth: 200,
      top: 144,
      left: 50,
    });
  });

  it("opens above and right-aligns to the trigger", () => {
    expect(flipMenuFixedStyle(rect, "up", "right", viewport)).toEqual({
      minWidth: 200,
      bottom: 504,
      right: 550,
    });
  });

  it("shifts a left-aligned menu back inside a narrow window", () => {
    const phone = { width: 375, height: 812 };
    const trigger = { ...rect, left: 295, right: 343, width: 48 };
    expect(flipMenuFixedStyle(trigger, "down", "left", phone, 208)).toEqual({
      minWidth: 48,
      top: 144,
      left: 159,
    });
  });

  it("shifts a right-aligned menu back inside the window", () => {
    const trigger = { ...rect, left: 20, right: 60, width: 40 };
    expect(flipMenuFixedStyle(trigger, "up", "right", viewport, 208)).toEqual({
      minWidth: 40,
      bottom: 504,
      right: 584,
    });
  });

  it("leaves a menu that fits where it is", () => {
    expect(flipMenuFixedStyle(rect, "down", "left", viewport, 208)).toEqual({
      minWidth: 200,
      top: 144,
      left: 50,
    });
  });
});

describe("openMenuSide", () => {
  // A 40px button in a 900px window, and a 300px menu.
  const side = (top: number, now: "up" | "down", menu = 300) =>
    openMenuSide({ top, bottom: top + 40 }, now, menu, 900);

  it("keeps its side while the menu fits there", () => {
    expect(side(550, "down")).toBe("down");
    expect(side(310, "up")).toBe("up");
  });

  it("changes sides once the menu would leave the window", () => {
    expect(side(560, "down")).toBe("up");
    expect(side(300, "up")).toBe("down");
  });

  it("takes the roomier side when the menu fits on neither", () => {
    expect(side(500, "down", 600)).toBe("up");
    expect(side(500, "up", 600)).toBe("up");
    expect(side(300, "up", 600)).toBe("down");
  });
});
