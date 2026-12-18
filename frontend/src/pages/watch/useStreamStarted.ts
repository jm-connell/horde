import { useEffect, useState } from "react";
import { usePlaybackSession } from "../../context/PlaybackContext";
import type { WatchSource } from "./useWatchVideo";

/** How long the page waits for a stream's first frame before asking anyway. */
export const STREAM_START_WAIT_MS = 8000;

/**
 * Whether the watch page may now make the requests a stream does not need to
 * start (its comments, related videos and download sizes): once its first
 * frame is ready or its loading failed, else after `STREAM_START_WAIT_MS`.
 * At once for a library video.
 *
 * Those requests are served by the same server process that is building the
 * stream's manifest and passing on its first segments, and the comments one
 * reads YouTube's watch page again: asked at once, they slowed the start by
 * about half a second.
 */
export function useStreamStarted(source: WatchSource | null): boolean {
  const { streamReady } = usePlaybackSession();
  const url = source?.kind === "stream" ? source.url : null;
  const [waitedFor, setWaitedFor] = useState<string | null>(null);
  useEffect(() => {
    if (url === null) return;
    const timer = window.setTimeout(
      () => setWaitedFor(url),
      STREAM_START_WAIT_MS
    );
    return () => window.clearTimeout(timer);
  }, [url]);
  return url === null || streamReady === url || waitedFor === url;
}
