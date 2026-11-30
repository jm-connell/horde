import { useEffect, useState } from "react";
import { useRelatedVideos } from "../../queries/videos";

/** "More like this" for a video, loading the next page when the sentinel scrolls into view. */
export function useRelatedFeed(videoId: number | undefined) {
  // The sentinel moves between layouts (sidebar, theater, the grid under the
  // video): held as state, so the observer follows it to its new element.
  const [sentinel, sentinelRef] = useState<HTMLDivElement | null>(null);
  const { videos, hasMore, loadingMore, loadMore } = useRelatedVideos(videoId);

  useEffect(() => {
    if (!hasMore || !sentinel) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) loadMore();
      },
      { rootMargin: "200px" }
    );
    io.observe(sentinel);
    return () => io.disconnect();
  }, [hasMore, loadMore, sentinel]);

  return { videos, loadingMore, sentinelRef };
}

export type RelatedFeed = ReturnType<typeof useRelatedFeed>;
