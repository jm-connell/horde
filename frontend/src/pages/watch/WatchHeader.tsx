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
import AddToPlaylist from "../../components/AddToPlaylist";
import StreamDownloadControl from "./StreamDownloadControl";
import type { StreamDownload } from "./useStreamDownload";
import type { WatchSource } from "./useWatchVideo";
import { ArrowIcon, ExternalIcon } from "../../components/icons";

/**
 * Title, channel, size/date/resolution line and (for a stream) the download
 * control. A stream shows no length or resolution here: the player and the
 * download control already show both.
 */
export default function WatchHeader({
  source,
  channelParam,
  streamDownload,
}: {
  source: WatchSource;
  channelParam: string;
  streamDownload: StreamDownload;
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
  // A stream that can be saved has its playlist and download controls here.
  const hasControls = !isLibrary && !isLive;
  const channelLink = channelName ? (
    <Link
      to={channelHref}
      className={`font-medium text-accent hover:underline max-sm:min-w-0 max-sm:truncate ${
        hasControls ? "max-sm:text-sm" : ""
      }`}
    >
      {channelName}
    </Link>
  ) : null;
  const posted = publishedAt ? (
    <span title={formatDate(publishedAt)} className="shrink-0">
      {formatRelative(publishedAt)}
    </span>
  ) : null;
  const backHref = channelParam
    ? `/?channel=${encodeURIComponent(channelParam)}`
    : "/";

  return (
    <div className="mt-5">
      <div className="flex items-start justify-between gap-3">
        <h1 className="min-w-0 flex-1 text-xl font-bold text-gray-100">
          {title}
        </h1>
        {!isLibrary && (
          <Link
            to={backHref}
            className="inline-flex shrink-0 items-center gap-1 text-sm text-gray-400 hover:text-accent"
          >
            <ArrowIcon />
            Back
          </Link>
        )}
      </div>
      {/* Phones keep the details on one line (the channel name truncates).
          Beside a stream's playlist and download controls that line is too
          short, so there the channel name and posted date get a line to
          themselves over the rest. Wider screens let the items wrap with the
          controls inline after them. */}
      <div className="mt-2 flex items-center gap-x-3 gap-y-1.5 text-sm text-gray-400 max-sm:gap-x-2 sm:flex-wrap">
        <div
          className={`flex min-w-0 flex-1 items-center gap-x-2 overflow-hidden whitespace-nowrap text-xs sm:contents sm:whitespace-normal sm:text-sm ${
            hasControls ? "max-sm:flex-wrap max-sm:gap-y-0.5" : ""
          }`}
        >
          {hasControls && channelLink ? (
            // The channel's line on a phone: the posted date joins it
            // ("Channel · 3d ago"), so the details stay two lines.
            <span className="flex min-w-0 items-center gap-x-1.5 max-sm:w-full sm:contents">
              {channelLink}
              {posted && (
                <span aria-hidden className="sm:hidden">
                  ·
                </span>
              )}
              {posted}
            </span>
          ) : (
            <>
              {channelLink}
              {posted}
            </>
          )}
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
              {/* Short on a phone, where the controls leave it little room. */}
              {hasControls && originalLabel === "YouTube" ? (
                <>
                  <span className="sm:hidden">YT</span>
                  <span className="max-sm:hidden">YouTube</span>
                </>
              ) : (
                originalLabel
              )}
              <ExternalIcon />
            </a>
          )}
        </div>
        {hasControls && (
          <div className="flex shrink-0 items-center gap-2">
            <AddToPlaylist
              streamUrl={source.url}
              buttonClassName="rounded-lg border border-ink-600 px-3 py-1 text-xs font-medium text-gray-300 hover:border-accent hover:text-accent"
            />
            <StreamDownloadControl download={streamDownload} />
          </div>
        )}
      </div>
    </div>
  );
}
