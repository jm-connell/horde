import { useEffect, useMemo, useState } from "react";
import { useStreamRelated } from "../../queries/preview";
import { useRelatedVideos } from "../../queries/videos";
import type { Video } from "../../types";
import { youtubeVideoIdFromUrl } from "../../utils";

/** Downloads listed under a downloaded video that has nothing to go on with. */
const MOST_DOWNLOADS = 48;
/** Downloads listed before the list goes on with videos from anywhere. */
const FIRST_DOWNLOADS = 24;

/**
 * "More like this" for a downloaded video or a stream, loading the next page
 * when the sentinel scrolls into view. A downloaded video's starts with other
 * downloads and goes on, when it came from YouTube, as a stream's does: with
 * videos that are downloaded or not.
 */
export function useRelatedFeed(
  video: Video | null | undefined,
  streamUrl: string | undefined
) {
  // The sentinel moves between layouts (sidebar, theater, the grid under the
  // video): held as state, so the observer follows it to its new element.
  const [sentinel, sentinelRef] = useState<HTMLDivElement | null>(null);
  const url = !video
    ? streamUrl
    : youtubeVideoIdFromUrl(video.source_url)
      ? (video.source_url ?? undefined)
      : undefined;
  const downloads = useRelatedVideos(
    video?.id,
    url ? FIRST_DOWNLOADS : MOST_DOWNLOADS
  );
  const { videos, complete } = downloads;
  // After the downloads, once you get there; at once when there are none.
  const found = useStreamRelated(
    url,
    !!video && !(complete && videos.length === 0)
  );
  const entries = useMemo(() => {
    // Kept from when this video was a stream: not before the downloads.
    if (video && !complete) return [];
    const listed = new Set<number | null | undefined>(videos.map((v) => v.id));
    return found.items.filter(
      (e) => e.video_id == null || !listed.has(e.video_id)
    );
  }, [video, complete, videos, found.items]);

  const part = !video || complete ? found : downloads;
  const hasMore = part === found ? found.hasMore : true;
  const { loadMore, loadingMore } = part;
  // A page that failed is not asked for again by itself: the end of the list
  // stays in view, so that would never stop.
  const failed = part.failed && !loadingMore;
  useEffect(() => {
    if (!hasMore || failed || loadingMore || !sentinel) return;
    const io = new IntersectionObserver(
      (hits) => {
        if (hits.some((e) => e.isIntersecting)) loadMore();
      },
      { rootMargin: "600px" }
    );
    io.observe(sentinel);
    return () => io.disconnect();
  }, [hasMore, failed, loadingMore, loadMore, sentinel]);

  return {
    /** The downloads that come first, under a downloaded video. */
    videos,
    /** The videos after them; all there are, for a stream. */
    entries,
    /** Nothing is known to list yet: the first answer is still to come. */
    loading: video
      ? downloads.loading ||
        (complete && videos.length === 0 && !!url && found.loading)
      : found.loading,
    loadingMore,
    failed,
    loadMore,
    sentinelRef,
  };
}

export type RelatedFeed = ReturnType<typeof useRelatedFeed>;
