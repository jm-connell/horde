import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
  type UIEvent,
  type WheelEvent,
} from "react";

/** Within this many pixels of the bottom counts as "at the newest message". */
const BOTTOM_SLACK_PX = 24;
/** The glide to the newest message closes most of the gap in ~200ms. */
const FOLLOW_TAU_MS = 70;
/** Keys that scroll the list back. */
const BACK_KEYS = new Set(["ArrowUp", "PageUp", "Home"]);

type Anchor = { id: string; top: number };

function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * A chat list that keeps the newest message at the bottom. New messages glide
 * in: whatever was on screen stays where it was (also when old messages drop
 * off the top), then the list eases down to the newest. Scrolling back pauses
 * that (the list stays put while messages keep arriving) until `jumpToLatest`
 * or scrolling back down. A move or resize of the panel settles at once.
 */
export function useChatScroll(
  listRef: RefObject<HTMLDivElement | null>,
  items: readonly unknown[],
  listShown: boolean
) {
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(false);
  // The first message in view and its distance from the top, so the list can
  // keep what is on screen in place as messages come and go.
  const anchorRef = useRef<Anchor | null>(null);
  // The list's height at the last look. A scroll that comes with a new height
  // is the layout's doing (the player moved or resized the panel, which also
  // resets the scroll offset), not the reader scrolling up.
  const heightRef = useRef(0);
  // Where the list was last seen; a scroll event that lands elsewhere is the
  // reader's.
  const topRef = useRef(0);
  const followRef = useRef(0);
  // A finger or the scrollbar is held: leave the list to the reader.
  const holdRef = useRef(false);

  const setPausedBoth = useCallback((value: boolean) => {
    pausedRef.current = value;
    setPaused(value);
  }, []);

  const captureAnchor = useCallback((el: HTMLDivElement) => {
    for (const child of Array.from(el.children) as HTMLElement[]) {
      if (child.offsetTop + child.offsetHeight > el.scrollTop) {
        const id = child.dataset.id;
        anchorRef.current = id
          ? { id, top: child.offsetTop - el.scrollTop }
          : null;
        return;
      }
    }
    anchorRef.current = null;
  }, []);

  const setTop = useCallback((el: HTMLDivElement, top: number) => {
    if (Math.abs(el.scrollTop - top) >= 1) el.scrollTop = top;
    topRef.current = el.scrollTop;
  }, []);

  /** Put what was on screen back where it was; false when it is gone. */
  const keepAnchor = useCallback(
    (el: HTMLDivElement) => {
      const anchor = anchorRef.current;
      if (!anchor) return false;
      const node = Array.from(el.children).find(
        (child) => (child as HTMLElement).dataset.id === anchor.id
      ) as HTMLElement | undefined;
      if (!node) return false;
      setTop(el, node.offsetTop - anchor.top);
      return true;
    },
    [setTop]
  );

  const stopFollow = useCallback(() => {
    if (followRef.current) cancelAnimationFrame(followRef.current);
    followRef.current = 0;
  }, []);

  const snapToNewest = useCallback(
    (el: HTMLDivElement) => {
      stopFollow();
      setTop(el, el.scrollHeight - el.clientHeight);
      captureAnchor(el);
    },
    [stopFollow, setTop, captureAnchor]
  );

  /** Ease down to the newest message, or go at once when motion is reduced
   * or it is more than a screen away. */
  const glideToNewest = useCallback(
    (el: HTMLDivElement) => {
      const gap = el.scrollHeight - el.clientHeight - el.scrollTop;
      if (gap <= 1) return;
      if (reducedMotion() || gap > el.clientHeight) {
        snapToNewest(el);
        return;
      }
      if (followRef.current) return; // already on its way; it aims afresh
      let last = performance.now();
      const step = (now: number) => {
        const list = listRef.current;
        if (!list || pausedRef.current || holdRef.current) {
          followRef.current = 0;
          return;
        }
        const target = list.scrollHeight - list.clientHeight;
        const left = target - list.scrollTop;
        const dt = Math.min(64, Math.max(0, now - last));
        last = now;
        if (left <= 1) {
          setTop(list, target);
          captureAnchor(list);
          followRef.current = 0;
          return;
        }
        const move = Math.max(1, left * (1 - Math.exp(-dt / FOLLOW_TAU_MS)));
        setTop(list, list.scrollTop + move);
        captureAnchor(list);
        followRef.current = requestAnimationFrame(step);
      };
      followRef.current = requestAnimationFrame(step);
    },
    [listRef, snapToNewest, setTop, captureAnchor]
  );

  /** After a move or resize: at the newest message, or the reader's place. */
  const settle = useCallback(
    (el: HTMLDivElement) => {
      if (pausedRef.current || holdRef.current) keepAnchor(el);
      else snapToNewest(el);
    },
    [keepAnchor, snapToNewest]
  );

  const pauseForReader = useCallback(() => {
    stopFollow();
    if (!pausedRef.current) setPausedBoth(true);
  }, [stopFollow, setPausedBoth]);

  const onScroll = (e: UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (el.clientHeight !== heightRef.current) {
      heightRef.current = el.clientHeight;
      settle(el);
      return;
    }
    if (Math.abs(el.scrollTop - topRef.current) < 1) return; // our own move
    // The reader scrolled.
    if (el.scrollTop < topRef.current) stopFollow();
    topRef.current = el.scrollTop;
    const atBottom =
      el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK_PX;
    if (atBottom === pausedRef.current) setPausedBoth(!atBottom);
    captureAnchor(el);
  };

  // Scrolling back by wheel or keys stops following at once, so the list never
  // pulls against the reader's own (smooth) scroll. (Only when there is
  // somewhere to go back to, and the wheel goes further than the slack at the
  // bottom: a trackpad's twitch is not reading back.)
  const onWheel = (e: WheelEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (e.deltaY >= 0 || el.scrollTop <= 0) return;
    const unit =
      e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? el.clientHeight : 1;
    const fromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (fromBottom - e.deltaY * unit > BOTTOM_SLACK_PX) pauseForReader();
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (BACK_KEYS.has(e.key) && e.currentTarget.scrollTop > 0) {
      pauseForReader();
    }
  };
  /** Leave the list to the reader until `ends` fires on the window. A finger
   * holds until it lifts (a pan cancels its pointer, not its touch). */
  const hold = (ends: string[]) => {
    stopFollow();
    holdRef.current = true;
    const release = () => {
      holdRef.current = false;
      for (const name of ends) window.removeEventListener(name, release);
    };
    for (const name of ends) window.addEventListener(name, release);
  };
  // A mouse or pen press on the list itself (not a message) is its scrollbar.
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerType !== "touch" && e.target === e.currentTarget) {
      hold(["pointerup", "pointercancel"]);
    }
  };
  const onTouchStart = () => hold(["touchend", "touchcancel"]);

  useLayoutEffect(() => {
    const el = listRef.current;
    if (!el) return;
    const kept = keepAnchor(el);
    if (pausedRef.current || holdRef.current) return;
    if (kept) glideToNewest(el);
    else snapToNewest(el);
  }, [items, listRef, keepAnchor, glideToNewest, snapToNewest]);

  useLayoutEffect(() => {
    const el = listRef.current;
    if (!listShown || !el) return;
    heightRef.current = el.clientHeight;
    const observer = new ResizeObserver(() => {
      heightRef.current = el.clientHeight;
      settle(el);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [listShown, listRef, settle]);

  useEffect(() => stopFollow, [stopFollow]);

  const jumpToLatest = () => {
    setPausedBoth(false);
    const el = listRef.current;
    if (el) glideToNewest(el);
  };

  return {
    paused,
    jumpToLatest,
    listProps: {
      onScroll,
      onWheel,
      onKeyDown,
      onPointerDown,
      onTouchStart,
    },
  };
}
