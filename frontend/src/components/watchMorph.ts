import { startTransition, useCallback, type MouseEvent } from "react";
import { useNavigate } from "react-router-dom";
import { usePlaybackSession } from "../context/PlaybackContext";
import { useIsMobile } from "../hooks/useIsMobile";
import { watchKey } from "../utils/watchHref";

/**
 * Opening a video from a card (DESIGN.md "Motion"): a view transition grows
 * the card's thumbnail into the watch page's player while the rest of the
 * page crossfades (timing in index.css, under `html[data-watch-morph]`).
 *
 * The name goes on the clicked thumbnail for the old page and on the player
 * for the new one, only for this navigation, so no two elements ever share
 * it. Where view transitions are missing, under reduced motion, in fit
 * window, and for a keyboard or modified click, the link navigates as usual.
 */
const NAME = "horde-watch-player";
/** At most this long the old page stays on screen while the player loads. */
const WAIT_MS = 300;

function canMorph(e: MouseEvent) {
  return (
    !e.defaultPrevented &&
    e.button === 0 &&
    !(e.metaKey || e.altKey || e.ctrlKey || e.shiftKey) &&
    // Enter on a focused card: keyboard actions do not animate.
    e.detail > 0 &&
    typeof document.startViewTransition === "function" &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * The watch page's player (WatchPlayerSection) once laid out: the one for
 * `key`, or any once the page has moved on from `href` (a stream the server
 * already has opens its library copy instead).
 */
function shownPlayer(href: string, key: string): HTMLElement | null {
  const { pathname, search } = window.location;
  const el = document.querySelector<HTMLElement>(
    pathname + search === href
      ? `[data-watch-player="${CSS.escape(key)}"]`
      : "[data-watch-player]"
  );
  return el && el.getBoundingClientRect().height > 0 ? el : null;
}

function morphInto(
  thumb: HTMLElement,
  href: string,
  key: string,
  go: () => void
) {
  const root = document.documentElement;
  let player: HTMLElement | null = null;
  const release = () => {
    thumb.style.viewTransitionName = "";
    delete thumb.dataset.watchMorphFrom;
  };
  root.dataset.watchMorph = "";
  thumb.style.viewTransitionName = NAME;
  // Only the picture travels (index.css hides the badges over it).
  thumb.dataset.watchMorphFrom = "";
  const transition = document.startViewTransition(async () => {
    // The old page is captured: from here on the name is the player's.
    release();
    // A transition keeps the old page up while the watch page's code loads,
    // where a sync update would commit the "Loading" fallback, and React
    // holds a shown fallback for at least 300ms.
    startTransition(go);
    const until = performance.now() + WAIT_MS;
    while (!(player = shownPlayer(href, key)) && performance.now() < until) {
      await new Promise((resolve) => setTimeout(resolve, 16));
    }
    // Not there in time: the thumbnail fades out with the old page.
    if (player) player.style.viewTransitionName = NAME;
  });
  // A skipped transition (another one started, the tab hidden) rejects
  // `ready` and navigates all the same; `finished` waits for the update.
  transition.ready.catch(() => undefined);
  const done = () => {
    delete root.dataset.watchMorph;
    release();
    if (player) player.style.viewTransitionName = "";
  };
  transition.finished.then(done, done);
}

/**
 * A card link's click handler: plays the morph into the page the link opens
 * and navigates, or leaves the click to the link.
 */
export function useWatchMorph() {
  const navigate = useNavigate();
  const { mode } = usePlaybackSession();
  const isMobile = useIsMobile();
  // Fit window keeps the player over the whole window, outside the page.
  const windowed = mode === "windowed" && !isMobile;
  return useCallback(
    (e: MouseEvent<HTMLAnchorElement>) => {
      const href = e.currentTarget.getAttribute("href");
      const key = href ? watchKey(href) : null;
      const thumb = e.currentTarget.querySelector<HTMLElement>(
        "[data-preview-frame]"
      );
      if (!href || key == null || !thumb || windowed || !canMorph(e)) return;
      e.preventDefault();
      morphInto(thumb, href, key, () => navigate(href));
    },
    [navigate, windowed]
  );
}
