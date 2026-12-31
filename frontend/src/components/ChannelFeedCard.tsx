import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { Link } from "react-router-dom";
import { api, streamUrl } from "../api";
import { usePlaybackSession } from "../context/PlaybackContext";
import type { QueueEntry } from "../context/playbackQueue";
import { useCardPreview } from "../hooks/useCardPreview";
import { useShownText } from "../hooks/useShownText";
import { useStreamWarmup } from "../hooks/useStreamWarmup";
import { maxPresetLabel } from "../presets";
import type { ChannelFeedEntry } from "../types";
import {
  formatPublishedAt,
  formatDuration,
  formatLikeRatio,
  formatResolution,
  formatViewCount,
  joinDotList,
  publishedAtTitle,
  youtubeListThumbnailUrl,
  youtubeThumbnailUrl,
} from "../utils";
import { formatViewerCount, formatViewers } from "../utils/followUrl";
import { enqueueYtPreview } from "../utils/ytPreviewQueue";
import { previewResumeFor } from "../utils/cardPreview";
import { setWatchResume } from "../utils/watchHandoff";
import { watchHref } from "../utils/watchHref";
import CardPreviewVideo from "./CardPreviewVideo";
import CardCopy, { type CardFact } from "./CardCopy";
import CardTitle from "./CardTitle";
import FadeImage from "./FadeImage";
import ThumbPlaceholder from "./ThumbPlaceholder";
import MatchReasonBadge from "./MatchReasonBadge";
import QueueButton from "./QueueButton";
import { useWatchMorph } from "./watchMorph";
import RollingNumber from "./RollingNumber";
import { visibleMatchReasonTip } from "../pages/libraryCatalogProgress";
import { CheckIcon, DownloadIcon, PlayIcon } from "./icons";
import { button } from "./buttons";

const maxResCache = new Map<string, string>();

function FeedChannelName({
  name,
  onChannelClick,
  className,
}: {
  name: string;
  onChannelClick?: () => void;
  className: string;
}) {
  if (!onChannelClick) {
    return <span className={className}>{name}</span>;
  }
  return (
    <span
      role="link"
      tabIndex={0}
      className={`${className} hover:text-accent`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onChannelClick();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        e.stopPropagation();
        onChannelClick();
      }}
    >
      {name}
    </span>
  );
}

function likeRatioTitle(
  likes: number | null | undefined,
  dislikes: number | null | undefined
): string {
  if (likes == null || dislikes == null) return "";
  return `${likes.toLocaleString()} likes · ${dislikes.toLocaleString()} dislikes (YouTube)`;
}

/**
 * The facts under a grid card's title: when, views, likes, and (optional, to
 * fill a taller row) that it is in the library. A live broadcast has no date:
 * its viewers stand beside the channel name.
 */
function feedFacts(entry: ChannelFeedEntry, inLibrary: boolean): CardFact[] {
  const facts: CardFact[] = [];
  if (entry.live_status !== "is_live") {
    const dateLabel = formatPublishedAt(
      entry.published_at,
      entry.published_label
    );
    if (dateLabel) {
      facts.push({
        text: dateLabel,
        title:
          publishedAtTitle(entry.published_at, entry.published_label) ||
          undefined,
      });
    }
  }
  if (entry.view_count != null) {
    facts.push({ text: formatViewCount(entry.view_count) });
  }
  const likeLabel = formatLikeRatio(entry.like_count, entry.dislike_count);
  if (likeLabel) {
    facts.push({
      text: likeLabel,
      title: likeRatioTitle(entry.like_count, entry.dislike_count),
    });
  }
  if (inLibrary) facts.push({ text: "In your library" });
  return facts;
}

/**
 * The bottom right of a grid card: its state or action (upcoming, downloaded,
 * or a small download button).
 */
function FeedAction({
  entry,
  inLibrary,
  downloading,
  onDownload,
}: {
  entry: ChannelFeedEntry;
  inLibrary: boolean;
  downloading?: boolean;
  onDownload: () => void;
}) {
  const { can } = useAuth();
  if (entry.live_status === "is_upcoming") return <UpcomingLabel />;
  if (inLibrary) {
    return (
      <span className="text-success" title="Downloaded">
        <CheckIcon className="text-sm" />
        <span className="sr-only">Downloaded</span>
      </span>
    );
  }
  if (!can("download")) return null;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onDownload();
      }}
      disabled={downloading}
      aria-label={`${downloading ? "Downloading" : "Download"} ${entry.title || "Untitled"}`}
      title={downloading ? "Downloading" : "Download"}
      // A 16px line holds a 20px button: the margins keep the line's height,
      // and the ::after widens what a finger can hit (44px on touch screens).
      className="relative -my-0.5 flex h-5 w-5 items-center justify-center rounded-sm text-accent after:absolute after:-inset-2 hover:bg-accent/15 disabled:animate-pulse disabled:opacity-60 [@media(pointer:coarse)]:after:-inset-3"
    >
      <DownloadIcon className="text-sm" />
    </button>
  );
}

/** How many watch a live broadcast now: "1.2K watching". */
function LiveViewers({ viewers }: { viewers: number }) {
  return (
    <span data-horde="live-viewers">
      <RollingNumber value={viewers} format={formatViewerCount} /> watching
    </span>
  );
}

/** A scheduled stream: nothing to download until it has aired. */
function UpcomingLabel() {
  return (
    <span className="text-xs font-medium leading-none text-muted">
      Upcoming
    </span>
  );
}

function FeedThumbnail({
  thumbSrc,
  duration,
  className,
  live = false,
  showDuration = true,
  matchTip,
  previewSrc,
  previewVideoId,
  previewActive,
  queueEntry,
  watchedOnYoutube = false,
  progress,
  viewers = null,
}: {
  /** A live broadcast's viewers, when the text below has no room for them. */
  viewers?: number | null;
  /** How much of it was watched (0 to 1): a bar along the bottom. */
  progress?: number;
  /** Shows a "+ Queue" button on hover. */
  queueEntry?: QueueEntry | null;
  /** The viewer watched it on YouTube (their imported Takeout history). */
  watchedOnYoutube?: boolean;
  thumbSrc: string | null;
  duration: string;
  className: string;
  /** A broadcast that is live right now: a LIVE badge instead of the length. */
  live?: boolean;
  showDuration?: boolean;
  matchTip?: string | null;
  previewSrc?: string | null;
  previewVideoId?: number | null;
  previewActive: boolean;
}) {
  const previewing = previewActive && Boolean(previewSrc);

  // YouTube's standard size exists for every video: tried when the stored
  // address (a size the video lacks, or one that went stale) gives nothing.
  const thumbRetrySrc = thumbSrc
    ? youtubeListThumbnailUrl(null, thumbSrc)
    : null;
  return (
    // min-h-0: in the card's flex column an aspect-ratio box would otherwise
    // grow to its image's own shape (YouTube's 4:3 live thumbnails, with
    // black bars baked in) instead of staying 16:9 and cropping it.
    <div data-preview-frame className={`relative min-h-0 ${className}`}>
      <div className="relative h-full w-full overflow-hidden rounded-[inherit] bg-ink-800/60">
        <div
          data-horde="card-picture"
          className={`relative h-full w-full transition-[scale,filter] duration-200 sm:group-hover:scale-105 ${
            previewing ? "" : "group-hover:brightness-[0.6]"
          }`}
        >
          {thumbSrc ? (
            <FadeImage
              decoding="async"
              width={320}
              height={180}
              src={thumbSrc}
              retrySrc={thumbRetrySrc}
              alt=""
              loading="lazy"
              className="h-full w-full object-cover"
              fallback={<ThumbPlaceholder />}
            />
          ) : (
            <ThumbPlaceholder />
          )}
          {previewSrc && previewVideoId != null ? (
            <CardPreviewVideo
              videoId={previewVideoId}
              src={previewSrc}
              startSec={0}
              active={previewActive}
            />
          ) : null}
        </div>
        <div
          className={`pointer-events-none absolute inset-0 z-10 flex items-center justify-center transition-opacity ${
            previewing ? "opacity-0" : "opacity-0 group-hover:opacity-100"
          }`}
        >
          {/* Takes the pointer to light up like "+ Queue"; a click is the card's. */}
          <span
            data-horde="card-play"
            className={`rounded-full bg-black/70 px-3 py-1.5 text-sm font-semibold text-white ring-1 ring-white/20 transition-colors duration-150 hover:bg-accent hover:text-on-accent ${
              previewing ? "" : "group-hover:pointer-events-auto"
            }`}
          >
            <PlayIcon />
          </span>
        </div>
        {live && (
          <span className="pointer-events-none absolute bottom-2 right-2 z-20 inline-flex items-center gap-1 rounded bg-red-600 px-1.5 py-0.5 text-xs font-bold tracking-wide text-white">
            <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-white" />
            LIVE
          </span>
        )}
        {live && viewers != null ? (
          <span className="pointer-events-none absolute bottom-2 left-2 z-20 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white">
            <LiveViewers viewers={viewers} />
          </span>
        ) : (
          watchedOnYoutube && (
            <span
              className="pointer-events-none absolute bottom-2 left-2 z-20 inline-flex items-center gap-1 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white"
              title="You watched this on YouTube"
            >
              <CheckIcon className="h-3 w-3" />
              Watched
            </span>
          )
        )}
        {!live && showDuration && duration && (
          <span
            className={`pointer-events-none absolute right-2 z-20 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white ${
              previewing ? "bottom-3.5" : "bottom-2"
            }`}
          >
            {duration}
          </span>
        )}
        {progress !== undefined && progress > 0 && !previewing && (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 h-1 bg-black/50">
            <div
              className="h-full bg-accent"
              style={{ width: `${Math.min(100, progress * 100)}%` }}
            />
          </div>
        )}
      </div>
      {queueEntry && <QueueButton entry={queueEntry} />}
      <MatchReasonBadge text={matchTip} />
    </div>
  );
}

export default function ChannelFeedCard({
  entry,
  channelName,
  layout,
  inLibrary,
  videoId,
  onDownload,
  downloading,
  skipRemotePreview = false,
  searchQuery = "",
  onChannelClick,
  progress,
  viewers,
  foot,
}: {
  /** How much of it was watched (0 to 1), shown on the thumbnail. */
  progress?: number;
  /** People watching a live broadcast right now, when known. */
  viewers?: number | null;
  entry: ChannelFeedEntry;
  channelName: string;
  /** `grid` drops the card chrome on small screens (the feed); `card` keeps it. */
  layout: "grid" | "list" | "card";
  inLibrary: boolean;
  videoId?: number;
  onDownload: () => void;
  downloading?: boolean;
  /** Skip yt-dlp max-res probes (catalog feeds already feel fast without them). */
  skipRemotePreview?: boolean;
  searchQuery?: string;
  onChannelClick?: (hit: { name: string; url: string | null }) => void;
  /** Lines kept free below the text (see CardCopy). */
  foot?: number;
}) {
  const { can } = useAuth();
  const mayDownload = can("download");
  const isLive = entry.live_status === "is_live";
  const thumbSrc = youtubeThumbnailUrl(entry.id, entry.thumbnail_url);
  const duration = formatDuration(entry.duration);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const { current } = usePlaybackSession();
  const libraryVideoId = videoId ?? entry.video_id ?? null;
  const previewSrc =
    inLibrary && libraryVideoId != null ? streamUrl(libraryVideoId) : null;
  const warmup = useStreamWarmup();
  const morph = useWatchMorph();
  const { ref: previewRef, active: previewActive } = useCardPreview({
    enabled: Boolean(previewSrc),
    blocked: libraryVideoId != null && current?.id === libraryVideoId,
  });
  const setRootRef = useCallback(
    (node: HTMLDivElement | null) => {
      cardRef.current = node;
      previewRef(node);
    },
    [previewRef]
  );
  const [maxRes, setMaxRes] = useState(() => {
    if (entry.library_height_px) {
      return formatResolution(entry.library_height_px);
    }
    if (entry.max_height) {
      return formatResolution(entry.max_height);
    }
    return maxResCache.get(entry.url) ?? "";
  });
  const viewCount = entry.view_count;
  // A live broadcast has no publish date yet: its LIVE badge says when.
  const dateLabel = isLive
    ? ""
    : formatPublishedAt(entry.published_at, entry.published_label);
  const dateTitle = isLive
    ? ""
    : publishedAtTitle(entry.published_at, entry.published_label);
  const href = watchHref(
    {
      ...entry,
      in_library: inLibrary || entry.in_library,
      video_id: videoId ?? entry.video_id,
    },
    channelName
  );
  const shown = useShownText();
  const foundBy = visibleMatchReasonTip(entry.match_reason, searchQuery);
  const matchTip = foundBy && shown(foundBy);
  const queueEntry: QueueEntry | null =
    href && entry.url
      ? {
          queue_kind: "stream",
          url: entry.url,
          href,
          title: entry.title || "Untitled",
          channel: channelName || entry.channel || null,
          thumbnail: thumbSrc,
          duration: entry.duration ?? null,
        }
      : null;
  const titleText = entry.title || "Untitled";
  const handleChannelClick = onChannelClick
    ? () =>
        onChannelClick({
          name: channelName,
          url: entry.channel_url ?? null,
        })
    : undefined;
  // The live list's count when the page has one (fresher), else the feed's.
  const liveViewers = isLive
    ? (viewers ?? entry.concurrent_view_count ?? null)
    : null;
  const watching = formatViewers(liveViewers);
  // Beside the channel name, or on the thumbnail when the name is too long.
  const [viewersFit, setViewersFit] = useState(true);
  const listStatsWith = (date: string) =>
    joinDotList([
      watching,
      duration,
      date,
      viewCount != null ? formatViewCount(viewCount) : "",
      formatLikeRatio(entry.like_count, entry.dislike_count),
    ]);
  const listStats = listStatsWith(dateLabel);
  // The tooltip names the calendar date the relative time stands for.
  const listStatsTip = listStatsWith(dateTitle || dateLabel);
  const listLikeTip = likeRatioTitle(entry.like_count, entry.dislike_count);

  useEffect(() => {
    if (entry.library_height_px) {
      setMaxRes(formatResolution(entry.library_height_px));
      return;
    }
    if (entry.max_height) {
      setMaxRes(formatResolution(entry.max_height));
      return;
    }
    const cachedRes = maxResCache.get(entry.url);
    if (cachedRes) {
      setMaxRes(cachedRes);
      return;
    }
    if (skipRemotePreview || inLibrary || !mayDownload) return;

    const el = cardRef.current;
    if (!el) return;
    const controller = new AbortController();
    const observer = new IntersectionObserver(
      ([hit]) => {
        if (!hit?.isIntersecting) return;
        observer.disconnect();
        enqueueYtPreview(
          () => api.previewDownload(entry.url, { background: true }),
          controller.signal
        )
          .then((preview) => {
            if (controller.signal.aborted || preview.is_playlist) return;
            const label = maxPresetLabel(preview.available_presets);
            if (label) {
              maxResCache.set(entry.url, label);
              setMaxRes(label);
            }
          })
          .catch(() => undefined);
      },
      { rootMargin: "120px" }
    );
    observer.observe(el);
    return () => {
      controller.abort();
      observer.disconnect();
    };
  }, [
    entry.url,
    entry.library_height_px,
    entry.max_height,
    skipRemotePreview,
    inLibrary,
    mayDownload,
  ]);

  const cardInner =
    layout === "list" ? (
      <div className="group flex w-full gap-3 rounded-xl bg-ink-900 p-2.5 ring-1 ring-ink-700">
        <FeedThumbnail
          thumbSrc={thumbSrc}
          duration={duration}
          live={isLive}
          showDuration={false}
          className="h-18 w-32 shrink-0 rounded-lg"
          matchTip={matchTip}
          previewSrc={previewSrc}
          previewVideoId={libraryVideoId}
          previewActive={previewActive}
          queueEntry={queueEntry}
          watchedOnYoutube={entry.youtube_watched}
        />
        <div className="relative flex min-w-0 flex-1 items-stretch">
          <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5 pr-24">
            <CardTitle
              text={titleText}
              className="line-clamp-2 text-sm font-semibold leading-5 text-gray-100 group-hover:text-accent"
            />
            <span className="wrap-break-word text-xs text-gray-400">
              <FeedChannelName
                name={channelName}
                onChannelClick={handleChannelClick}
                className="wrap-break-word text-xs leading-4 text-gray-400"
              />
            </span>
            <p
              className="truncate text-xs leading-4 text-muted"
              title={
                listLikeTip
                  ? `${listStatsTip}${listStatsTip ? " · " : ""}${listLikeTip}`
                  : listStatsTip || undefined
              }
            >
              {listStats}
            </p>
          </div>
          <div className="flex h-full min-h-18 shrink-0 flex-col items-end justify-between py-0.5 pl-3">
            {isLive ? null : entry.live_status === "is_upcoming" ? (
              <UpcomingLabel />
            ) : !inLibrary ? (
              can("download") ? (
                <button
                  type="button"
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    onDownload();
                  }}
                  disabled={downloading}
                  className={button("primary", "sm")}
                >
                  {downloading ? "Downloading" : "Download"}
                </button>
              ) : null
            ) : (
              <span className="rounded-lg bg-success/15 px-3 py-1.5 text-sm font-medium text-success ring-1 ring-success/40">
                Downloaded
              </span>
            )}
            {maxRes && (
              <span className="mt-auto pb-0.5 text-[10px] font-medium text-muted">
                {maxRes}
              </span>
            )}
          </div>
        </div>
      </div>
    ) : (
      <div
        className={
          layout === "card"
            ? "ui-card group flex h-full flex-col overflow-hidden rounded-xl bg-ink-900 ring-1 ring-ink-700"
            : "ui-card video-card--feed group flex h-full flex-col overflow-hidden max-sm:rounded-none max-sm:bg-transparent max-sm:ring-0 sm:rounded-xl sm:bg-ink-900 sm:ring-1 sm:ring-ink-700"
        }
      >
        <FeedThumbnail
          thumbSrc={thumbSrc}
          duration={duration}
          live={isLive}
          viewers={viewersFit ? null : liveViewers}
          className="aspect-video w-full"
          progress={progress}
          matchTip={matchTip}
          previewSrc={previewSrc}
          previewVideoId={libraryVideoId}
          previewActive={previewActive}
          queueEntry={queueEntry}
          watchedOnYoutube={entry.youtube_watched}
        />
        <CardCopy
          title={titleText}
          channel={channelName}
          renderChannel={(className) => (
            <FeedChannelName
              name={channelName}
              onChannelClick={handleChannelClick}
              className={className}
            />
          )}
          channelNote={
            liveViewers != null && watching
              ? { text: watching, node: <LiveViewers viewers={liveViewers} /> }
              : null
          }
          onChannelNoteFits={setViewersFit}
          facts={feedFacts(entry, inLibrary)}
          // Above something else, one fact will do: the rest only when it fits.
          required={foot ? 1 : feedFacts(entry, false).length}
          resolution={maxRes}
          foot={foot}
          action={
            isLive ? null : (
              <FeedAction
                entry={entry}
                inLibrary={inLibrary}
                downloading={downloading}
                onDownload={onDownload}
              />
            )
          }
          className={`transition-colors duration-200 ${
            previewActive ? "max-sm:bg-accent/10" : ""
          }`}
        />
      </div>
    );

  return (
    <div
      ref={setRootRef}
      {...warmup(href)}
      data-horde="feed-card"
      data-preview-active={previewActive ? "true" : undefined}
      className={
        layout === "grid"
          ? "ui-card-enter h-full max-sm:border-b max-sm:border-ink-700 max-sm:last:border-b-0"
          : layout === "card"
            ? "ui-card-enter h-full"
            : "ui-card-enter"
      }
    >
      {href ? (
        <Link
          to={href}
          className="block h-full"
          onPointerDown={morph.onPointerDown}
          onPointerCancel={morph.onPointerCancel}
          onClick={(e) => {
            if (libraryVideoId != null) {
              const resumeAt = previewResumeFor(libraryVideoId);
              if (resumeAt != null) setWatchResume(libraryVideoId, resumeAt);
            }
            morph.onClick(e);
          }}
        >
          {cardInner}
        </Link>
      ) : (
        cardInner
      )}
    </div>
  );
}
