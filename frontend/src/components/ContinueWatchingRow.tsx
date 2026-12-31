import { useCallback, useEffect, useRef, useState } from "react";
import type { ChannelFeedEntry, ContinueStream, Video } from "../types";
import ChannelFeedCard from "./ChannelFeedCard";
import VideoCard from "./VideoCard";
import { useConfirm } from "../context/ConfirmContext";
import { ChevronIcon, CloseIcon } from "./icons";

interface Props {
  videos: Video[];
  /** Streamed (not downloaded) videos left part-way, mixed in by watch time. */
  streams?: ContinueStream[];
  /** Videos watched on YouTube lately (from the import), last. */
  youtube?: ChannelFeedEntry[];
  showProgress?: boolean;
  onDismiss: (id: number) => void;
  onDismissAll: (ids: number[]) => void;
  onDismissYoutube?: (ids: string[]) => void;
  onDownloadYoutube?: (entry: ChannelFeedEntry) => void;
}

/** A library video or a stream left part-way, with when it was last watched. */
type Started =
  | { video: Video; stream?: undefined; at: number }
  | { video?: undefined; stream: ContinueStream; at: number };

function watchProgress(video: Video): number | undefined {
  if (!video.duration_sec || video.duration_sec <= 0) return undefined;
  if (video.last_position_sec <= 0) return undefined;
  return Math.min(1, video.last_position_sec / video.duration_sec);
}

/** A card's slot in the row; from tablets up it follows the Card size setting. */
const slotClass =
  "group ui-card-hover-area relative w-56 shrink-0 sm:w-[calc(16rem*var(--video-card-scale,1))]";

const arrowClass =
  "ui-panel ui-interactive absolute top-1/2 z-10 -translate-y-1/2 rounded-lg border border-ink-700 bg-ink-900 px-2.5 py-1.5 text-sm text-gray-300 hover:border-accent hover:text-accent disabled:pointer-events-none";

export default function ContinueWatchingRow({
  videos,
  streams = [],
  youtube = [],
  showProgress = true,
  onDismiss,
  onDismissAll,
  onDismissYoutube,
  onDownloadYoutube,
}: Props) {
  const confirm = useConfirm();
  const scrollRef = useRef<HTMLDivElement>(null);
  const scrollingRef = useRef(false);
  const [canScrollLeft, setCanScrollLeft] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);

  const updateScrollState = useCallback(() => {
    const el = scrollRef.current;
    if (!el || scrollingRef.current) return;
    const maxScroll = el.scrollWidth - el.clientWidth;
    setCanScrollLeft(el.scrollLeft > 4);
    setCanScrollRight(maxScroll > 4 && el.scrollLeft < maxScroll - 4);
  }, []);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    updateScrollState();
    el.addEventListener("scroll", updateScrollState, { passive: true });
    const ro = new ResizeObserver(updateScrollState);
    ro.observe(el);
    return () => {
      el.removeEventListener("scroll", updateScrollState);
      ro.disconnect();
    };
  }, [videos, streams, youtube, updateScrollState]);

  const scrollByDir = (dir: -1 | 1) => {
    const el = scrollRef.current;
    if (!el || scrollingRef.current) return;
    const row = el.querySelector<HTMLElement>(":scope > div");
    const card = row?.querySelector<HTMLElement>(":scope > div");
    const gap = row
      ? Number.parseFloat(getComputedStyle(row).columnGap) || 16
      : 16;
    const step = card ? card.offsetWidth + gap : el.clientWidth * 0.75;
    if (step <= 0) return;
    const visibleCount = Math.max(1, Math.floor(el.clientWidth / step));
    const page = Math.max(1, visibleCount - 1);
    const maxScroll = el.scrollWidth - el.clientWidth;
    const target = Math.max(
      0,
      Math.min(maxScroll, el.scrollLeft + dir * page * step)
    );
    if (Math.abs(target - el.scrollLeft) < 4) return;

    scrollingRef.current = true;
    el.scrollTo({ left: target, behavior: "smooth" });
    const done = () => {
      if (!scrollingRef.current) return;
      scrollingRef.current = false;
      updateScrollState();
    };
    el.addEventListener("scrollend", done, { once: true });
    globalThis.setTimeout(done, 500);
  };

  if (videos.length + streams.length + youtube.length === 0) return null;

  // Downloaded and streamed videos share one order: most recently watched first.
  const started: Started[] = [
    ...videos.map((video) => ({
      video,
      at: Date.parse(video.last_watched_at ?? "") || 0,
    })),
    ...streams.map((stream) => ({
      stream,
      at: Date.parse(stream.last_watched_at) || 0,
    })),
  ].sort((a, b) => b.at - a.at);

  const clearAll = async () => {
    const ok = await confirm({
      title: "Clear Continue watching?",
      body: "The videos leave this row in this browser. Your history stays, with where you stopped, and a video comes back here when you watch more of it.",
      confirmLabel: "Clear all",
      cancelLabel: "Keep them",
    });
    if (!ok) return;
    onDismissAll(videos.map((v) => v.id));
    onDismissYoutube?.([...streams, ...youtube].map((e) => e.id ?? e.url));
  };

  return (
    <section className="mb-4 sm:mb-6">
      <div className="mb-1.5 flex items-center justify-between gap-2 sm:mb-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-400">
          Continue watching
        </h2>
        <button
          onClick={() => void clearAll()}
          className="text-xs text-muted hover:text-accent"
        >
          Clear all
        </button>
      </div>

      <div className="relative px-1 sm:px-2">
        <button
          type="button"
          onClick={() => scrollByDir(-1)}
          disabled={!canScrollLeft}
          aria-hidden={!canScrollLeft}
          aria-label="Scroll left"
          className={`${arrowClass} -left-3 hidden sm:block ${canScrollLeft ? "" : "invisible"}`}
        >
          <ChevronIcon className="rotate-90" />
        </button>
        <button
          type="button"
          onClick={() => scrollByDir(1)}
          disabled={!canScrollRight}
          aria-hidden={!canScrollRight}
          aria-label="Scroll right"
          className={`${arrowClass} -right-3 hidden sm:block ${canScrollRight ? "" : "invisible"}`}
        >
          <ChevronIcon className="-rotate-90" />
        </button>

        <div
          ref={scrollRef}
          data-fade-left={canScrollLeft || undefined}
          data-fade-right={canScrollRight || undefined}
          className="scroll-fade overflow-x-auto scroll-smooth px-1 py-2 scrollbar-none sm:py-3 [&::-webkit-scrollbar]:hidden"
        >
          <div className="flex gap-4">
            {started.map(({ video: v, stream: e }) =>
              v ? (
                <div key={v.id} className={slotClass}>
                  <button
                    onClick={() => onDismiss(v.id)}
                    className="absolute left-2 top-2 z-10 rounded-full bg-black/70 px-1.5 py-0.5 text-xs text-white opacity-100 hover:bg-black hover:text-white sm:opacity-0 sm:group-hover:opacity-100"
                    title="Remove from continue watching"
                    aria-label="Remove from continue watching"
                  >
                    <CloseIcon />
                  </button>
                  <VideoCard
                    video={v}
                    progress={showProgress ? watchProgress(v) : undefined}
                  />
                </div>
              ) : (
                <div
                  key={e.url}
                  className={slotClass}
                  data-continue-stream={e.id ?? undefined}
                >
                  <button
                    onClick={() => onDismissYoutube?.([e.id ?? e.url])}
                    className="absolute left-2 top-2 z-10 rounded-full bg-black/70 px-1.5 py-0.5 text-xs text-white opacity-100 hover:bg-black hover:text-white sm:opacity-0 sm:group-hover:opacity-100"
                    title="Remove from continue watching"
                    aria-label="Remove from continue watching"
                  >
                    <CloseIcon />
                  </button>
                  <ChannelFeedCard
                    entry={e}
                    channelName={e.channel || "Unknown channel"}
                    layout="card"
                    inLibrary={false}
                    onDownload={() => onDownloadYoutube?.(e)}
                    skipRemotePreview
                    progress={
                      showProgress && e.duration && e.duration > 0
                        ? Math.min(1, e.position_sec / e.duration)
                        : undefined
                    }
                  />
                </div>
              )
            )}
            {youtube.map((e) => (
              <div
                key={e.url}
                className={slotClass}
                data-continue-youtube={e.id ?? undefined}
              >
                <button
                  onClick={() => onDismissYoutube?.([e.id ?? e.url])}
                  className="absolute left-2 top-2 z-10 rounded-full bg-black/70 px-1.5 py-0.5 text-xs text-white opacity-100 hover:bg-black hover:text-white sm:opacity-0 sm:group-hover:opacity-100"
                  title="Remove from continue watching"
                  aria-label="Remove from continue watching"
                >
                  <CloseIcon />
                </button>
                <ChannelFeedCard
                  entry={e}
                  channelName={e.channel || "Unknown channel"}
                  layout="card"
                  inLibrary={false}
                  onDownload={() => onDownloadYoutube?.(e)}
                  skipRemotePreview
                />
                <span className="pointer-events-none absolute right-2 top-2 z-10 rounded-full bg-black/70 px-2 py-0.5 text-[11px] font-medium text-white">
                  Watched on YouTube
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <hr className="mt-2 border-ink-700/80 sm:mt-8" />
    </section>
  );
}
