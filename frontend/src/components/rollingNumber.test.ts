import { describe, expect, it } from "vitest";
import { CELLS, REST, rollTo, slots } from "./rollingNumber";

describe("rollTo", () => {
  it("rolls forward when the number went up", () => {
    expect(rollTo(REST + 3, 7, true)).toEqual({ pos: REST + 7, animate: true });
  });

  it("rolls backward when the number went down", () => {
    expect(rollTo(REST + 7, 3, false)).toEqual({
      pos: REST + 3,
      animate: true,
    });
  });

  it("goes on through 9 to 0 on the way up instead of turning back", () => {
    // 39 -> 40: the units go 9 -> 0 one cell forward, not nine back.
    expect(rollTo(REST + 9, 0, true)).toEqual({
      pos: REST + 10,
      animate: true,
    });
  });

  it("goes back through 0 to 9 on the way down", () => {
    expect(rollTo(REST + 0, 9, false)).toEqual({
      pos: REST - 1,
      animate: true,
    });
  });

  it("keeps a digit that did not change", () => {
    expect(rollTo(REST + 5, 5, true)).toEqual({
      pos: REST + 5,
      animate: false,
    });
  });

  it("rolls on from where an unfinished roll stopped", () => {
    // A wheel still at cell 25 (showing 5) after a roll that did not settle.
    expect(rollTo(25, 8, true)).toEqual({ pos: 28, animate: true });
  });

  it("jumps to the middle run when the roll would run off the wheel", () => {
    expect(rollTo(CELLS - 1, 3, true)).toEqual({
      pos: REST + 3,
      animate: false,
    });
    expect(rollTo(0, 7, false)).toEqual({ pos: REST + 7, animate: false });
  });
});

describe("slots", () => {
  it("splits digits from fixed characters", () => {
    expect(slots("9,776 watching").map((s) => s.digit)).toEqual([
      9,
      null,
      7,
      7,
      6,
      ...Array(9).fill(null),
    ]);
  });

  it("keys slots from the right so the units keep theirs as numbers grow", () => {
    const short = slots("999");
    const long = slots("1,000");
    expect(short[short.length - 1].key).toBe(0);
    expect(long[long.length - 1].key).toBe(0);
    expect(long.find((s) => s.char === "1")?.key).toBe(4);
  });
});
