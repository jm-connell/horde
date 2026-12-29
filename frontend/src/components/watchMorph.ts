import {
  QueryObserver,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  startTransition,
  useCallback,
  useEffect,
  useRef,
  type MouseEvent,
  type PointerEvent,
} from "react";
import { useNavigate } from "react-router-dom";
import { usePlaybackSession } from "../context/PlaybackContext";
import { useIsMobile } from "../hooks/useIsMobile";
import { queryKeys } from "../queries/keys";
import { videoDetailQuery } from "../queries/videos";
import { streamUrlFromHref, watchKey } from "../utils/watchHref";
import { withoutBase } from "../basePath";

/**
 * Opening a video from a card (DESIGN.md "Motion"): a view transition grows
 * the card's thumbnail into the watch page's player while the rest of the
 * page crossfades (timing in index.css, under `html[data-watch-morph]`).
 *
 * The name goes on the clicked thumbnail for the old page and on the player
 * for the new one, only for this navigation, so no two elements ever share
 * it. It plays only when the video's details are loaded already (a press on
 * a library card starts loading them, a rest on a stream card warms them),
 * so it never waits on the network. Otherwise, where view transitions are
 * missing, under reduced motion, in fit window, and for a keyboard or
 * modified click, the link navigates as usual.
 */
const NAME = "horde-watch-player";
/** At most this long the old page stays up while the watch page renders the
 *  player (its details are loaded already, so this is a render, not a fetch). */
const WAIT_MS = 300;
/** A press keeps a library video's details this long for its click. */
const HOLD_MS = 1500;

function morphable() {
  return (
    typeof document.startViewTransition === "function" &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function canMorph(e: MouseEvent) {
  return (
    !e.defaultPrevented &&
    e.button === 0 &&
    !(e.metaKey || e.altKey || e.ctrlKey || e.shiftKey) &&
    // Enter on a focused card: keyboard actions do not animate.
    e.detail > 0 &&
    morphable()
  );
}

/** The library video a watch href opens, else null (a stream, or an
 *  offline-only download, whose details never come from the server). */
function libraryId(href: string | null): number | null {
  const id = href ? /^\/watch\/(\d+)(?:[?#]|$)/.exec(href)?.[1] : undefined;
  return id === undefined ? null : Number(id);
}

/** Whether the watch page for `href` finds its details loaded already. */
function detailsLoaded(client: QueryClient, href: string): boolean {
  const id = libraryId(href);
  const url = id == null ? streamUrlFromHref(href) : null;
  const key =
    id != null
      ? queryKeys.videos.detail(id)
      : url != null
        ? queryKeys.preview.meta(url)
        : null;
  return key != null && client.getQueryData(key) !== undefined;
}

/**
 * The watch page's player (WatchPlayerSection) once laid out: the one for
 * `key`, or any once the page has moved on from `href` (a stream the server
 * already has opens its library copy instead).
 */
function shownPlayer(href: string, key: string): HTMLElement | null {
  const { pathname, search } = window.location;
  const el = document.querySelector<HTMLElement>(
    withoutBase(pathname) + search === href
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
  // The page under a view transition takes no pointer input (not even with
  // pointer-events: none on its pseudo-elements, in Chromium): a press ends
  // the transition instead, so the page has the next one.
  const skip = () => transition.skipTransition();
  window.addEventListener("pointerdown", skip, true);
  const done = () => {
    window.removeEventListener("pointerdown", skip, true);
    delete root.dataset.watchMorph;
    release();
    if (player) player.style.viewTransitionName = "";
  };
  transition.finished.then(done, done);
}

/** Where a router link goes, as the app writes it: the link has the base path. */
const hrefOf = (link: HTMLAnchorElement) =>
  withoutBase(link.getAttribute("href") ?? "");

/**
 * A card link's handlers: a press on a library card loads the video's
 * details for the click (held until the card goes, or HOLD_MS), and the
 * click plays the morph into the page the link opens and navigates, or
 * leaves the click to the link.
 */
export function useWatchMorph() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { mode } = usePlaybackSession();
  const isMobile = useIsMobile();
  // Fit window keeps the player over the whole window, outside the page.
  const windowed = mode === "windowed" && !isMobile;
  const held = useRef<(() => void) | null>(null);
  const release = useCallback(() => {
    held.current?.();
    held.current = null;
  }, []);
  useEffect(() => release, [release]);

  const onPointerDown = useCallback(
    (e: PointerEvent<HTMLAnchorElement>) => {
      release();
      const id = libraryId(hrefOf(e.currentTarget));
      if (id == null || e.button !== 0 || windowed || !morphable()) return;
      // The watch page reads the same query (gcTime 0: nothing from an
      // earlier visit), so this observer only keeps it until it mounts.
      const observer = new QueryObserver(client, videoDetailQuery(id));
      const stop = observer.subscribe(() => undefined);
      const timer = window.setTimeout(release, HOLD_MS);
      held.current = () => {
        window.clearTimeout(timer);
        stop();
      };
    },
    [client, release, windowed]
  );

  const onClick = useCallback(
    (e: MouseEvent<HTMLAnchorElement>) => {
      const href = hrefOf(e.currentTarget);
      const key = href ? watchKey(href) : null;
      const thumb = e.currentTarget.querySelector<HTMLElement>(
        "[data-preview-frame]"
      );
      if (
        !href ||
        key == null ||
        !thumb ||
        windowed ||
        !canMorph(e) ||
        !detailsLoaded(client, href)
      ) {
        return;
      }
      e.preventDefault();
      // As a Link does: opening the page already shown replaces it.
      const { pathname, search, hash } = window.location;
      const replace = withoutBase(pathname) + search + hash === href;
      morphInto(thumb, href, key, () => navigate(href, { replace }));
    },
    [client, navigate, windowed]
  );

  return { onPointerDown, onPointerCancel: release, onClick };
}
