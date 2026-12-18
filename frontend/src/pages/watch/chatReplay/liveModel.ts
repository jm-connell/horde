/**
 * Live chat that follows the viewer's position in a live stream's DVR window:
 * the server filters its buffer at the moment being watched (and a little
 * after it); these rules queue what it sends, show each message when the
 * picture reaches it, decide when a rewind needs a fresh read, and word the
 * note for chat older than Horde holds. Pure, so it is unit-tested.
 */
import type { ChatReplayItem, LiveChatPage } from "../../../types";
import { CHAT_KEEP } from "./model";

/** Falling this much further behind live between reads reads the chat afresh. */
export const LIVE_RESET_MS = 5_000;
/** The picture this far before the furthest point it reached since the last
 * fresh read is a rewind: the chat is read afresh. */
export const REWIND_RESET_SEC = 2;
/** Messages due at once come out over about this long, not in one clump. */
export const DRAIN_MS = 1_000;
/** A message this late is shown at once (a late batch, a tab coming back). */
export const MAX_LATE_MS = 10_000;
/** A read whose moment disagrees with the running estimate by more than
 * this moves the estimate onto it (a seek or a reload), not part way. */
export const ANCHOR_SNAP_MS = 3_000;
/** How far each read moves the estimate toward what it measured: the player's
 * live edge is sampled once a second, so single reads are a second off. */
export const ANCHOR_GAIN = 0.3;
/** Playback faster than this between reads is a jump (seek, reload). */
const MAX_RATE = 4;
const JUMP_SLACK_SEC = 1;

/** What the page holds: the messages shown (newest last), and those fetched
 * but not yet reached by the picture (by send time). */
export type LiveFeed = {
  shown: ChatReplayItem[];
  pending: ChatReplayItem[];
};

export const EMPTY_FEED: LiveFeed = { shown: [], pending: [] };

/**
 * Add a page: drop what YouTube deleted (shown or not), queue new messages
 * once, in send order. A reset starts over.
 */
export function ingestLive(
  feed: LiveFeed,
  page: LiveChatPage,
  reset: boolean
): LiveFeed {
  const base = reset ? EMPTY_FEED : feed;
  const removed = new Set(page.removed ?? []);
  const shown = removed.size
    ? base.shown.filter((i) => !removed.has(i.id))
    : base.shown;
  const pending = base.pending.filter((i) => !removed.has(i.id));
  const seen = new Set([...shown, ...pending].map((i) => i.id));
  for (const item of page.items ?? []) {
    if (!seen.has(item.id) && !removed.has(item.id)) {
      seen.add(item.id);
      pending.push(item);
    }
  }
  // Stable: messages sent in the same millisecond keep their arrival order.
  pending.sort((a, b) => a.offset_ms - b.offset_ms);
  return {
    shown: shown.length === base.shown.length ? base.shown : shown,
    pending,
  };
}

/**
 * Show the queued messages the picture has reached (`momentMs`). One at a
 * time as each comes due; when several are due together (YouTube delivered
 * them late, or many were sent at once) they come out over about `DRAIN_MS`,
 * a few per call, so the list moves steadily instead of jumping. `flush`
 * (a fresh read) and messages over `MAX_LATE_MS` late show at once. Returns
 * `feed` itself when nothing changes.
 */
export function releaseDue(
  feed: LiveFeed,
  momentMs: number,
  elapsedMs: number,
  flush = false,
  keep = CHAT_KEEP
): LiveFeed {
  const { pending } = feed;
  let due = 0;
  while (due < pending.length && pending[due].offset_ms <= momentMs) due += 1;
  if (due === 0) return feed;
  let count = due;
  if (!flush) {
    let late = 0;
    while (late < due && pending[late].offset_ms < momentMs - MAX_LATE_MS) {
      late += 1;
    }
    const rest = due - late;
    const paced = Math.max(1, Math.ceil((rest * elapsedMs) / DRAIN_MS));
    count = late + Math.min(rest, paced);
  }
  return {
    shown: [...feed.shown, ...pending.slice(0, count)].slice(-keep),
    pending: pending.slice(count),
  };
}

/** The moment being watched (send time, epoch ms) at a playback position. */
export type MomentAnchor = {
  momentMs: number;
  positionSec: number;
  /** When it was taken (`Date.now()`). */
  atMs: number;
};

/**
 * The moment being watched now: the anchor's, moved on by how far playback
 * moved since (so it holds while paused and keeps pace at any speed). `null`
 * after a jump (a seek, or the player reloading the stream) until a read
 * anchors it again.
 */
export function momentAt(
  anchor: MomentAnchor,
  positionSec: number,
  nowMs: number
): number | null {
  const moved = positionSec - anchor.positionSec;
  const elapsed = Math.max(0, nowMs - anchor.atMs) / 1000;
  if (moved < -JUMP_SLACK_SEC || moved > elapsed * MAX_RATE + JUMP_SLACK_SEC) {
    return null;
  }
  return anchor.momentMs + moved * 1000;
}

/**
 * Anchor a read's answer: the moment it measured (`cutoffMs`, at the position
 * the read was asked at). Close to what the last anchor predicts, the anchor
 * moves part way, averaging out the player's coarse view of its live edge; far
 * from it (a seek the prediction missed, a reload), it moves onto the read.
 */
export function nextAnchor(
  anchor: MomentAnchor | null,
  cutoffMs: number,
  positionSec: number,
  atMs: number
): MomentAnchor {
  if (anchor) {
    const predicted =
      anchor.momentMs + (positionSec - anchor.positionSec) * 1000;
    const off = cutoffMs - predicted;
    if (Math.abs(off) <= ANCHOR_SNAP_MS) {
      return {
        momentMs: predicted + off * ANCHOR_GAIN,
        positionSec,
        atMs,
      };
    }
  }
  return { momentMs: cutoffMs, positionSec, atMs };
}

/** Where playback has been since the last fresh read: how far behind live the
 * last read was, and the furthest position the picture had reached. */
export type Travel = { behindMs: number; furthestSec: number };

/**
 * Whether a read at `positionSec` (`behindMs` behind live) starts afresh, and
 * the travel to keep. A rewind does, however it was made: the picture is more
 * than `REWIND_RESET_SEC` before the furthest point it reached since the last
 * fresh read (one jump, or several five-second steps with a read after each),
 * or it is over `LIVE_RESET_MS` further behind live than at the last read (the
 * player reloading the stream further back, where positions start over).
 * Pausing does not: the picture holds while live moves on a little per read.
 */
export function rewindCheck(
  travel: Travel | null,
  behindMs: number,
  positionSec: number
): { reset: boolean; travel: Travel } {
  const reset =
    travel !== null &&
    (travel.furthestSec - positionSec > REWIND_RESET_SEC ||
      behindMs > travel.behindMs + LIVE_RESET_MS);
  const furthestSec =
    reset || travel === null
      ? positionSec
      : Math.max(travel.furthestSec, positionSec);
  return { reset, travel: { behindMs, furthestSec } };
}

/** When the viewer is earlier than the oldest message Horde holds. */
export function unavailableNote(
  earliestMs: number | null | undefined,
  cutoffMs: number
): string | null {
  if (earliestMs == null || cutoffMs >= earliestMs) return null;
  const d = new Date(earliestMs);
  const hhmm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return `Chat from before ${hhmm} isn't available.`;
}
