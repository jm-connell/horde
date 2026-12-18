import { describe, expect, it } from "vitest";
import type {
  ChatReplayItem,
  LiveChatPage,
  StreamPreviewMeta,
} from "../../../types";
import type { WatchSource } from "../useWatchVideo";
import { CHAT_KEEP, chatTarget } from "./model";
import {
  ANCHOR_GAIN,
  EMPTY_FEED,
  MAX_LATE_MS,
  ingestLive,
  momentAt,
  nextAnchor,
  releaseDue,
  rewindCheck,
  type Travel,
  unavailableNote,
} from "./liveModel";

const T0 = 1_763_740_800_000;

function item(id: string, offset = T0): ChatReplayItem {
  return {
    id,
    offset_ms: offset,
    kind: "text",
    author: "Ada",
    badges: [],
    runs: [{ text: id }],
  };
}

function page(items: ChatReplayItem[], removed: string[] = []): LiveChatPage {
  return {
    status: "ok",
    items,
    removed,
    next_after: 1,
    earliest_ms: T0,
    cutoff_ms: T0,
  };
}

const ids = (items: ChatReplayItem[]) => items.map((i) => i.id);

describe("ingestLive", () => {
  it("queues new messages once, by send time, and drops deleted ones", () => {
    let feed = ingestLive(
      EMPTY_FEED,
      page([item("b", T0 + 2), item("a", T0 + 1)]),
      false
    );
    expect(ids(feed.pending)).toEqual(["a", "b"]);
    feed = releaseDue(feed, T0 + 1, 0, true);
    feed = ingestLive(
      feed,
      page([item("b", T0 + 2), item("c", T0 + 3)]),
      false
    );
    expect(ids(feed.shown)).toEqual(["a"]);
    expect(ids(feed.pending)).toEqual(["b", "c"]);
    feed = ingestLive(feed, page([], ["a", "c"]), false);
    expect(ids(feed.shown)).toEqual([]);
    expect(ids(feed.pending)).toEqual(["b"]);
  });

  it("a reset starts over", () => {
    const feed = releaseDue(
      ingestLive(EMPTY_FEED, page([item("a"), item("b", T0 + 9)]), false),
      T0,
      0,
      true
    );
    const fresh = ingestLive(feed, page([item("z")]), true);
    expect(ids(fresh.shown)).toEqual([]);
    expect(ids(fresh.pending)).toEqual(["z"]);
  });
});

describe("releaseDue", () => {
  const queued = (offsets: number[]) =>
    ingestLive(
      EMPTY_FEED,
      page(offsets.map((o, n) => item(`m${n}`, T0 + o))),
      false
    );

  it("shows each message when the picture reaches it", () => {
    let feed = queued([0, 500, 1_000]);
    expect(releaseDue(feed, T0 - 1, 100)).toBe(feed);
    feed = releaseDue(feed, T0, 100);
    expect(ids(feed.shown)).toEqual(["m0"]);
    feed = releaseDue(feed, T0 + 600, 100);
    expect(ids(feed.shown)).toEqual(["m0", "m1"]);
    expect(ids(feed.pending)).toEqual(["m2"]);
  });

  it("spreads messages that come due together over about a second", () => {
    let feed = queued(Array.from({ length: 20 }, () => 0));
    const perTick: number[] = [];
    for (let t = 0; t < 30 && feed.pending.length; t++) {
      const before = feed.shown.length;
      feed = releaseDue(feed, T0, 100);
      perTick.push(feed.shown.length - before);
    }
    expect(Math.max(...perTick)).toBeLessThanOrEqual(2);
    expect(feed.pending).toHaveLength(0);
    // All out within about two seconds of 100 ms steps.
    expect(perTick.length).toBeLessThanOrEqual(20);
  });

  it("a fresh read and very late messages show at once", () => {
    const offsets = Array.from({ length: 20 }, () => 0);
    expect(releaseDue(queued(offsets), T0, 100, true).pending).toHaveLength(0);
    const late = releaseDue(
      queued([...offsets, MAX_LATE_MS + 1]),
      T0 + MAX_LATE_MS + 1,
      100
    );
    // The 20 well past due at once, the one just due with them.
    expect(late.pending).toHaveLength(0);
  });

  it("keeps at most CHAT_KEEP", () => {
    const feed = releaseDue(
      queued(Array.from({ length: CHAT_KEEP + 50 }, (_, n) => n)),
      T0 + CHAT_KEEP + 50,
      0,
      true
    );
    expect(feed.shown).toHaveLength(CHAT_KEEP);
    expect(feed.shown[CHAT_KEEP - 1].id).toBe(`m${CHAT_KEEP + 49}`);
  });
});

describe("the moment being watched", () => {
  const anchor = { momentMs: T0, positionSec: 100, atMs: 0 };

  it("moves with playback and holds while paused", () => {
    expect(momentAt(anchor, 101.5, 1_500)).toBe(T0 + 1_500);
    expect(momentAt(anchor, 100, 5_000)).toBe(T0);
    expect(momentAt(anchor, 103, 1_500)).toBe(T0 + 3_000); // 2x
  });

  it("a slow read still anchors: position and time are both taken when asked", () => {
    // Asked at 0 ms with the picture at 100 s; the answer took 2 s to come.
    const slow = nextAnchor(null, T0, 100, 0);
    expect(momentAt(slow, 102, 2_000)).toBe(T0 + 2_000);
  });

  it("is unknown after a jump until a read anchors it", () => {
    expect(momentAt(anchor, 40, 1_000)).toBeNull(); // seek back, or a reload
    expect(momentAt(anchor, 160, 1_000)).toBeNull(); // seek ahead
  });

  it("a read moves the anchor part way, or onto it when far off", () => {
    const first = nextAnchor(null, T0, 100, 0);
    expect(first).toEqual(anchor);
    // One second on, the read says the moment is 500 ms later than predicted.
    const near = nextAnchor(first, T0 + 1_500, 101, 1_000);
    expect(near.momentMs).toBe(T0 + 1_000 + 500 * ANCHOR_GAIN);
    // A seek: the prediction follows the position, so the read agrees.
    expect(nextAnchor(first, T0 - 60_000, 40, 1_000).momentMs).toBe(
      T0 - 60_000
    );
    // A reload starts the media clock over: the read wins.
    const far = nextAnchor(first, T0 + 2_000, 0, 2_000);
    expect(far).toEqual({ momentMs: T0 + 2_000, positionSec: 0, atMs: 2_000 });
  });
});

describe("rewindCheck", () => {
  /** Reads at these (behind live ms, position s): which start afresh. */
  function resets(reads: [number, number][]): boolean[] {
    let travel: Travel | null = null;
    return reads.map(([behindMs, positionSec]) => {
      const check = rewindCheck(travel, behindMs, positionSec);
      travel = check.travel;
      return check.reset;
    });
  }

  it("a jump back reads afresh; drift, pausing and going live do not", () => {
    expect(resets([[20_000, 100]])).toEqual([false]);
    // Playing: behind live wobbles with the once-a-second edge sample.
    expect(
      resets([
        [20_000, 100],
        [21_000, 102],
        [19_500, 104],
      ])
    ).toEqual([false, false, false]);
    // Paused: the picture holds while live moves on, a read every 2 s.
    expect(
      resets([
        [20_000, 100],
        [22_000, 100],
        [24_000, 100],
      ])
    ).toEqual([false, false, false]);
    // Scrubbed back a minute in one go.
    expect(
      resets([
        [20_000, 100],
        [80_000, 40],
      ])
    ).toEqual([false, true]);
    // Back to live: newer messages follow.
    expect(
      resets([
        [80_000, 40],
        [3_000, 117],
      ])
    ).toEqual([false, false]);
  });

  it("five-second steps back each read afresh, though each reads soon after", () => {
    // Each press of the seek bar's left arrow is read about 0.3 s later (the
    // page asks where the picture went): behind live grows by under 5 s each
    // time, but the picture is well before where it had got.
    expect(
      resets([
        [20_000, 100],
        [20_000, 102],
        [24_700, 97.3],
        [29_400, 92.6],
        [34_100, 87.9],
      ])
    ).toEqual([false, false, true, true, true]);
  });

  it("a reload that lands further behind live reads afresh", () => {
    // The media clock starts over, so the position says nothing; live does.
    expect(
      resets([
        [20_000, 3_600],
        [45_000, 3_610],
      ])
    ).toEqual([false, true]);
  });
});

describe("unavailableNote", () => {
  it("says from when chat is missing", () => {
    const d = new Date(T0);
    const hhmm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    expect(unavailableNote(T0, T0 - 1)).toBe(
      `Chat from before ${hhmm} isn't available.`
    );
    expect(unavailableNote(T0, T0)).toBeNull();
    expect(unavailableNote(null, T0)).toBeNull();
  });
});

describe("chatTarget for a live stream", () => {
  it("is live and known", () => {
    const source: WatchSource = {
      kind: "stream",
      url: "https://www.youtube.com/watch?v=livevideo01",
      meta: { is_live: true } as StreamPreviewMeta,
    };
    expect(chatTarget(source)).toEqual({
      youtubeId: "livevideo01",
      known: true,
      live: true,
    });
  });
});
