import { useEffect, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  formatDate,
  formatRelative,
  formatResolution,
  formatSize,
  formatViewCount,
  safeHref,
  watchProcessingLabel,
} from "../../utils";
import { extractYouTubeId } from "../../hooks/useSponsorBlock";
import { useLiveViewers } from "../../queries/follows";
import RollingNumber from "../../components/RollingNumber";
import { isYoutubeChannelUrl } from "../../utils/followUrl";
import { saveChannelUrl } from "../libraryStorage";
import type { WatchSource } from "./useWatchVideo";
import { ExternalIcon } from "../../components/icons";

/**
 * The title, on a row of its own, and under it the channel, size/date/resolution
 * line, which the page's buttons share where there is room for them, else they
 * have the row under it (a phone). A stream shows no length or resolution here:
 * the player and the download panel already show both.
 */
export default function WatchHeader({
  source,
  channelParam,
  buttons,
}: {
  source: WatchSource;
  channelParam: string;
  buttons: ReactNode;
}) {
  const isLibrary = source.kind === "library";
  const isLive = !isLibrary && Boolean(source.meta.is_live);
  // While a YouTube broadcast is live, how many watch it now stands in for
  // its views (other sites' live streams have no such count).
  const liveViewers = useLiveViewers(
    isLive && source.kind === "stream"
      ? extractYouTubeId(source.meta.source_url ?? source.url, "")
      : null
  );
  const title = isLibrary
    ? source.video.title
    : source.meta.title || "Untitled";
  const channelName = isLibrary
    ? source.video.channel
    : source.meta.channel || channelParam;
  // The library cannot say where a streamed video's channel lives, so its page
  // finds the address here (#280).
  const streamChannelUrl = isLibrary ? null : source.meta.channel_url;
  useEffect(() => {
    if (
      channelName &&
      streamChannelUrl &&
      isYoutubeChannelUrl(streamChannelUrl)
    )
      saveChannelUrl(channelName, streamChannelUrl);
  }, [channelName, streamChannelUrl]);
  // When it was posted, as relative time with the date as its tooltip. A live
  // broadcast has none to show: it is live now.
  const publishedAt = isLibrary
    ? source.video.published_at
    : isLive
      ? null
      : source.meta.published_at;
  const resolution = isLibrary
    ? formatResolution(source.video.height_px)
    : null;
  const processingLabel = isLibrary ? watchProcessingLabel(source.video) : null;
  const channelHref = channelName
    ? `/?channel=${encodeURIComponent(channelName)}`
    : "/";
  // Streams link back to the page they were opened from.
  const originalHref = isLibrary
    ? undefined
    : safeHref(source.meta.source_url ?? source.url);
  const originalLabel =
    originalHref && extractYouTubeId(originalHref, "") ? "YouTube" : "Source";
  const channelLink = channelName ? (
    <Link
      to={channelHref}
      className="font-medium text-accent hover:underline max-sm:min-w-0 max-sm:truncate"
    >
      {channelName}
    </Link>
  ) : null;
  const posted = publishedAt ? (
    <span title={formatDate(publishedAt)} className="shrink-0">
      {formatRelative(publishedAt)}
    </span>
  ) : null;
  return (
    <div className="mt-5">
      <h1 className="text-xl font-bold text-gray-100">{title}</h1>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        {/* Phones keep the details on one line (the channel name truncates). */}
        <div className="flex min-w-0 items-center gap-x-3 gap-y-1.5 text-sm text-gray-400 max-sm:gap-x-2 max-sm:overflow-hidden max-sm:text-xs max-sm:whitespace-nowrap sm:flex-wrap">
          {channelLink}
          {posted}
          {isLibrary && <span>{formatSize(source.video.file_size)}</span>}
          {isLive && (
            <span className="inline-flex items-center gap-1.5 text-xs text-gray-400">
              <span
                aria-hidden
                className="h-1.5 w-1.5 rounded-full bg-red-500/80"
              />
              Live
            </span>
          )}
          {isLive && liveViewers != null && (
            <span data-horde="live-viewers">
              <RollingNumber value={liveViewers} /> watching
            </span>
          )}
          {!isLibrary &&
            liveViewers == null &&
            source.meta.view_count != null && (
              <span>{formatViewCount(source.meta.view_count)}</span>
            )}
          {resolution && (
            <span className="text-xs text-muted">{resolution}</span>
          )}
          {processingLabel && (
            <span
              className="inline-flex items-center gap-0.5 text-[11px] text-muted"
              role="status"
              aria-live="polite"
            >
              processing {processingLabel}
              <span className="horde-processing-ellipsis" aria-hidden>
                …
              </span>
            </span>
          )}
          {isLibrary &&
            source.video.frame_rate &&
            source.video.frame_rate > 60 && (
              <span className="text-xs text-muted">
                {Math.round(source.video.frame_rate)}fps
              </span>
            )}
          {originalHref && (
            <a
              href={originalHref}
              target="_blank"
              rel="noreferrer"
              title={`Open on ${originalLabel}`}
              aria-label={originalLabel}
              className="inline-flex items-center gap-0.5 text-xs text-gray-400 hover:text-accent"
            >
              {originalLabel}
              <ExternalIcon />
            </a>
          )}
        </div>
        <div className="sm:ml-auto">{buttons}</div>
      </div>
    </div>
  );
}
