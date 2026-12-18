import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../../api";
import {
  type ChatItemsStore,
  chatItemsStore,
  fixedChatItems,
} from "./chatItems";
import {
  EMPTY_FEED,
  type LiveFeed,
  type MomentAnchor,
  type Travel,
  ingestLive,
  momentAt,
  nextAnchor,
  releaseDue,
  rewindCheck,
  unavailableNote,
} from "./liveModel";
import type { ChatReplayState, ChatReplayStatus } from "./useChatReplay";

/** How often the server's buffer is read. */
const TICK_MS = 2_000;
/** How often queued messages are checked against the picture. */
const SHOW_MS = 100;
/** Read this far past the moment being watched, so messages are at hand
 * before the picture reaches them. */
const AHEAD_MS = 30_000;
/** After a seek, wait this long for the player's figures to settle, and read
 * at most this often while it keeps jumping (a drag along the seek bar). */
const JUMP_SETTLE_MS = 200;
const JUMP_READ_MS = 500;
/** Failed reads in a row (each waiting a little longer) before giving up. */
const MAX_FAILURES = 3;

export type LiveChatState = Omit<ChatReplayState, "items"> & {
  /** The messages on show, read by the panel alone: they change up to ten
   * times a second, and the page around it need not render for each. */
  items: ChatItemsStore;
  /** "Chat from before HH:MM isn't available." when the viewer is that early. */
  note: string | null;
};

const NO_ITEMS = fixedChatItems([]);

/**
 * A live broadcast's chat at the moment being watched. Every 2 s it reads what
 * the server holds up to a little past the viewer (`getBehindLiveSec()` behind
 * the live edge), after the last message read; a rewind (one jump or several
 * small steps) reads afresh from that moment. Messages wait in a queue and
 * show one by one as the picture (`getPositionSec()`) reaches their send time,
 * so the list moves steadily instead of in clumps. One request at a time; a failed read is tried again a
 * little later, and only three in a row stop reading until `retry`. `null`
 * stops.
 */
export function useLiveChat(
  videoId: string | null,
  getBehindLiveSec: () => number | null,
  getPositionSec: () => number
): LiveChatState {
  const [status, setStatus] = useState<ChatReplayStatus>("idle");
  const [items] = useState(chatItemsStore);
  const [note, setNote] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const getBehind = useRef(getBehindLiveSec);
  const getPosition = useRef(getPositionSec);
  // The video the state below was read for.
  const stateFor = useRef<string | null>(null);

  useEffect(() => {
    getBehind.current = getBehindLiveSec;
    getPosition.current = getPositionSec;
  }, [getBehindLiveSec, getPositionSec]);

  useEffect(() => {
    stateFor.current = videoId;
    items.set([]);
    setNote(null);
    setErrorCode(null);
    if (!videoId) {
      setStatus("idle");
      return;
    }
    setStatus("loading");
    let cancelled = false;
    let inFlight = false;
    // Failed reads in a row, and ticks to skip before the next try.
    let failures = 0;
    let skip = 0;
    let after = 0;
    let travel: Travel | null = null;
    let feed: LiveFeed = EMPTY_FEED;
    let anchor: MomentAnchor | null = null;
    let lastShow = performance.now();
    // When the moment was first unknown (a seek), and the last read for one.
    let jumpSeenAt: number | null = null;
    let jumpReadAt = -Infinity;
    const controller = new AbortController();

    const stop = () => {
      cancelled = true;
      window.clearInterval(readTimer);
      window.clearInterval(showTimer);
    };

    const publish = (next: LiveFeed) => {
      if (next.shown !== feed.shown) items.set(next.shown);
      feed = next;
    };

    const read = () => {
      if (cancelled || inFlight) return;
      const behindMs = Math.max(0, (getBehind.current() ?? 0) * 1000);
      // Position and time together: the answer's moment is where the
      // picture was when it was asked, however long it takes to come back.
      const positionSec = getPosition.current();
      const askedAt = Date.now();
      const check = rewindCheck(travel, behindMs, positionSec);
      const reset = check.reset;
      if (reset) after = 0;
      travel = check.travel;
      inFlight = true;
      api
        .liveChat(videoId, behindMs, after, AHEAD_MS, {
          signal: controller.signal,
        })
        .then(
          (page) => {
            if (cancelled) return;
            inFlight = false;
            if (page.status !== "ok") {
              stop();
              setStatus(page.status);
              return;
            }
            failures = 0;
            const fresh = reset || after === 0;
            after = page.next_after ?? after;
            anchor = nextAnchor(anchor, page.cutoff_ms, positionSec, askedAt);
            let next = ingestLive(feed, page, fresh);
            if (fresh) {
              // A first read or a rewind: what was already said shows at
              // once; only what follows is paced.
              const moment =
                momentAt(anchor, getPosition.current(), Date.now()) ??
                page.cutoff_ms;
              next = releaseDue(next, moment, 0, true);
            }
            publish(next);
            setNote(unavailableNote(page.earliest_ms, page.cutoff_ms));
            setStatus("ok");
          },
          (error: unknown) => {
            if (cancelled) return;
            inFlight = false;
            // A blip (Wi-Fi, a busy server, a restart) is tried again, each
            // time a little later; only repeated failures show the error.
            failures += 1;
            if (failures < MAX_FAILURES) {
              skip = failures;
              return;
            }
            stop();
            setErrorCode(
              error instanceof ApiError ? (error.code ?? null) : null
            );
            setStatus("error");
          }
        );
    };

    const readTick = () => {
      if (skip > 0) {
        skip -= 1;
        return;
      }
      read();
    };

    const show = () => {
      if (cancelled || !anchor) return;
      const now = performance.now();
      const elapsed = now - lastShow;
      lastShow = now;
      const moment = momentAt(anchor, getPosition.current(), Date.now());
      if (moment === null) {
        // A seek or reload: ask where the picture is now rather than guess,
        // once the player's figures have settled, and not on every step of a
        // drag along the seek bar.
        jumpSeenAt ??= now;
        if (
          skip === 0 &&
          now - jumpSeenAt >= JUMP_SETTLE_MS &&
          now - jumpReadAt >= JUMP_READ_MS
        ) {
          jumpReadAt = now;
          read();
        }
        return;
      }
      jumpSeenAt = null;
      publish(releaseDue(feed, moment, elapsed));
    };

    const readTimer = window.setInterval(readTick, TICK_MS);
    const showTimer = window.setInterval(show, SHOW_MS);
    read();
    return () => {
      stop();
      controller.abort();
    };
  }, [videoId, attempt, items]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  if (stateFor.current !== videoId) {
    return {
      status: videoId ? "loading" : "idle",
      items: NO_ITEMS,
      errorCode: null,
      note: null,
      retry,
    };
  }
  return { status, items, errorCode, note, retry };
}
