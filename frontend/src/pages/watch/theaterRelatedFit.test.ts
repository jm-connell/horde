import { describe, expect, it } from "vitest";
import { besideCount, threadsFit } from "./theaterRelatedFit";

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

describe("threadsFit", () => {
  it("shortens the threads to end level with the last card", () => {
    // Four cards end at 836px, 64px above the comments at 900px.
    expect(
      threadsFit({
        threads: 576,
        content: 1500,
        room: 900,
        shown: [card(0), card(1), card(2), card(3)],
        count: 4,
      })
    ).toBe(512);
  });

  it("lengthens them when the last card reaches past the comments", () => {
    // The fifth card ends at 1048px, 48px past the comments at 1000px.
    expect(
      threadsFit({
        threads: 576,
        content: 1500,
        room: 1000,
        shown: [card(0), card(1), card(2), card(3), card(4)],
        count: 5,
      })
    ).toBe(624);
  });

  it("lengthens them no further than their comments go", () => {
    // The fifth card would need 624px of threads; the comments are 600px.
    const fifth = {
      threads: 576,
      room: 1000,
      shown: [card(0), card(1), card(2), card(3), card(4)],
      count: 5,
    };
    expect(threadsFit({ ...fifth, content: 600 })).toBe(600);
    // All of a short list shown: it stays as it is, not padded.
    expect(threadsFit({ ...fifth, threads: 500, content: 500 })).toBe(500);
  });

  it("goes by the cards that stay, not those on their way out", () => {
    expect(
      threadsFit({
        threads: 400,
        content: 1500,
        room: 530,
        shown: [card(0), card(1), card(2), card(3)],
        count: 3,
      })
    ).toBe(494);
  });

  it("leaves the threads be with no cards beside, none measured or none shown", () => {
    const shown = [card(0), card(1)];
    expect(
      threadsFit({ threads: 400, content: 900, room: 300, shown, count: 0 })
    ).toBe(null);
    // A third card on its way in has not been measured yet.
    expect(
      threadsFit({ threads: 400, content: 900, room: 600, shown, count: 3 })
    ).toBe(null);
    // No threads (comments off or loading): only the actions are there.
    expect(
      threadsFit({ threads: 0, content: 0, room: 300, shown, count: 1 })
    ).toBe(null);
  });

  it("does not squeeze the threads to nothing under tall actions", () => {
    // One card ends at 200px; the comments column reaches 330px with only
    // 150px of it threads.
    expect(
      threadsFit({
        threads: 150,
        content: 900,
        room: 330,
        shown: [card(0)],
        count: 1,
      })
    ).toBe(150);
    expect(
      threadsFit({
        threads: 300,
        content: 900,
        room: 450,
        shown: [card(0)],
        count: 1,
      })
    ).toBe(192);
  });
});
