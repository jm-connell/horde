import { useEffect, useRef, type CSSProperties, type RefObject } from "react";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import {
  AMBIENT_BRIGHTNESS,
  AMBIENT_OPACITY,
  isLightInk,
} from "./ambientLight";

/** The frame is sampled this small: enough for its colors, nothing more. */
const SAMPLE_W = 16;
const SAMPLE_H = 9;
/** How often the light follows a playing video. */
const SAMPLE_MS = 1500;
/** Each new light fades in over the last for this long. */
const FADE_MS = 600;
/** A burst of seeks (dragging the seek bar) draws once it settles. */
const SEEK_SETTLE_MS = 200;

function pageIsLight(): boolean {
  return isLightInk(
    getComputedStyle(document.documentElement).getPropertyValue("--ink-950")
  );
}

/**
 * Light from the picture around the theater player (Settings → Playback →
 * Ambient light). While the video plays, every SAMPLE_MS and on seek, its
 * current frame is drawn into a 16×9 canvas that is stretched behind the
 * player, blurred and faint; two canvases take turns, so each new light
 * fades in over the last. Paused, it keeps the last light. Nothing runs per
 * video frame: the page only redraws a tiny canvas now and then.
 *
 * The page decides when it is wanted (theater, not on a phone); this also
 * stays dark under reduced transparency, on a light page, in
 * picture-in-picture and while the tab is hidden.
 */
export default function AmbientLight({
  dockRef,
}: {
  /** The player's dock: the playing `<video>` is inside it. */
  dockRef: RefObject<HTMLElement | null>;
}) {
  const reducedTransparency = useMediaQuery(
    "(prefers-reduced-transparency: reduce)"
  );
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const dock = dockRef.current;
    const root = rootRef.current;
    if (reducedTransparency || !dock || !root) return;
    const layers = Array.from(root.querySelectorAll("canvas"));
    let front = 0;
    let timer = 0;
    let settle = 0;
    // A source the browser would not let us draw (the light stops for it).
    let refusedSrc: string | null = null;

    const update = (draw: boolean) => {
      // The player may swap its <video> (a stream's DASH or file element).
      const video = dock.querySelector("video");
      const shown =
        video != null &&
        video.currentSrc !== refusedSrc &&
        document.pictureInPictureElement !== video &&
        !pageIsLight();
      root.toggleAttribute("data-lit", shown);
      const run = shown && !video.paused && !video.ended && !document.hidden;
      if (run && !timer) {
        timer = window.setInterval(() => update(true), SAMPLE_MS);
      } else if (!run && timer) {
        window.clearInterval(timer);
        timer = 0;
      }
      if (
        !draw ||
        !shown ||
        document.hidden ||
        document.fullscreenElement ||
        video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA
      ) {
        return;
      }
      // Settle the light still fading in first: drawing under it mid-fade
      // (a seek right after play) would dim the page for a moment.
      for (const a of layers[front].getAnimations()) a.finish();
      const next = layers[1 - front];
      const ctx = next.getContext("2d");
      if (!ctx) return;
      // Average the frame's colors rather than pick a few of its pixels.
      ctx.imageSmoothingQuality = "high";
      try {
        // Only taints the canvas for a cross-origin video (nothing reads it
        // back); a browser that refuses outright throws. Stop quietly then.
        ctx.drawImage(video, 0, 0, SAMPLE_W, SAMPLE_H);
      } catch {
        refusedSrc = video.currentSrc;
        update(false);
        return;
      }
      next.style.zIndex = "1";
      layers[front].style.zIndex = "0";
      next.animate({ opacity: [0, 1] }, FADE_MS);
      front = 1 - front;
    };
    const onDraw = () => update(true);
    const onState = () => update(false);
    const onSeeked = () => {
      window.clearTimeout(settle);
      settle = window.setTimeout(onDraw, SEEK_SETTLE_MS);
    };
    const onVisibility = () => update(!document.hidden);

    // Media events do not bubble, but they pass the dock on the way down.
    const media: [string, () => void][] = [
      ["loadeddata", onDraw],
      ["playing", onDraw],
      ["seeked", onSeeked],
      ["pause", onState],
      ["ended", onState],
      ["enterpictureinpicture", onState],
      ["leavepictureinpicture", onDraw],
    ];
    for (const [type, fn] of media) dock.addEventListener(type, fn, true);
    document.addEventListener("visibilitychange", onVisibility);
    // The player moves into the dock after the page mounts, maybe already
    // playing (expanded from the mini player): no media event says so.
    const arrival = new MutationObserver(onDraw);
    arrival.observe(dock, { childList: true });
    update(true);
    return () => {
      for (const [type, fn] of media) dock.removeEventListener(type, fn, true);
      document.removeEventListener("visibilitychange", onVisibility);
      arrival.disconnect();
      window.clearInterval(timer);
      window.clearTimeout(settle);
    };
  }, [dockRef, reducedTransparency]);

  if (reducedTransparency) return null;
  return (
    <div
      ref={rootRef}
      aria-hidden
      data-horde="ambient-light"
      // Full bleed like the theater player and reaching past it below (the
      // opaque player covers the rest); behind everything else on the page,
      // so text and panels sit over it. One blur for both canvases, clipped
      // at the top (clip-path applies after the filter) so none of it
      // spreads under the top bar. Dimmed before it is laid over the page,
      // so text under the player keeps its contrast over a bright frame.
      className="pointer-events-none absolute top-0 -bottom-16 left-1/2 -z-10 w-[calc(100vw-var(--horde-chat-dock,0px))] -translate-x-1/2 opacity-0 [clip-path:inset(0_0_-200px_0)] transition-opacity duration-700 data-lit:opacity-(--ambient-opacity)"
      style={
        {
          "--ambient-opacity": AMBIENT_OPACITY,
          filter: `blur(56px) brightness(${AMBIENT_BRIGHTNESS})`,
        } as CSSProperties
      }
    >
      {[0, 1].map((i) => (
        <canvas
          key={i}
          width={SAMPLE_W}
          height={SAMPLE_H}
          className="absolute inset-0 h-full w-full"
        />
      ))}
    </div>
  );
}
