import { describe, expect, it } from "vitest";
import { besideCount } from "./theaterRelatedFit";

const card = (i: number, height = 200, gap = 12) => ({
  top: i * (height + gap),
  height,
});

describe("besideCount", () => {
  it("estimates from the column width before any card is shown", () => {
    // 320px wide: a 180px picture and its text, 244px a card.
    expect(
      besideCount({
        room: 760,
        width: 320,
        gap: 12,
        shown: [],
        total: 20,
        cap: null,
      })
    ).toBe(3);
  });

  it("fills the room with measured cards, the last up to half past its end", () => {
    // Four end at 836px; a fifth would end at 1048px.
    expect(
      besideCount({
        room: 900,
        width: 320,
        gap: 12,
        shown: [card(0), card(1)],
        total: 20,
        cap: null,
      })
    ).toBe(4);
    // 48px past the end is under half its 200px.
    expect(
      besideCount({
        room: 1000,
        width: 320,
        gap: 12,
        shown: [card(0), card(1)],
        total: 20,
        cap: null,
      })
    ).toBe(5);
  });

  it("drops cards that reach more than half past the comments", () => {
    // The third ends at 624px: 94px past 530px stays, 104px past 520px goes.
    expect(
      besideCount({
        room: 530,
        width: 320,
        gap: 12,
        shown: [card(0), card(1), card(2), card(3)],
        total: 20,
        cap: null,
      })
    ).toBe(3);
    expect(
      besideCount({
        room: 520,
        width: 320,
        gap: 12,
        shown: [card(0), card(1), card(2), card(3)],
        total: 20,
        cap: null,
      })
    ).toBe(2);
    expect(
      besideCount({
        room: 420,
        width: 320,
        gap: 12,
        shown: [card(0), card(1), card(2), card(3)],
        total: 20,
        cap: null,
      })
    ).toBe(2);
  });

  it("shows none beside collapsed comments", () => {
    expect(
      besideCount({
        room: 40,
        width: 320,
        gap: 12,
        shown: [],
        total: 20,
        cap: null,
      })
    ).toBe(0);
    expect(
      besideCount({
        room: 0,
        width: 320,
        gap: 12,
        shown: [card(0)],
        total: 20,
        cap: null,
      })
    ).toBe(0);
  });

  it("never shows more than there are, or more than fitted before", () => {
    expect(
      besideCount({
        room: 5000,
        width: 320,
        gap: 12,
        shown: [],
        total: 2,
        cap: null,
      })
    ).toBe(2);
    expect(
      besideCount({
        room: 1000,
        width: 320,
        gap: 12,
        shown: [card(0), card(1)],
        total: 20,
        cap: 3,
      })
    ).toBe(3);
  });
});
