import { useEffect, useState } from "react";
import { api } from "../api";
import type { StreamWatchWrite } from "../types";
import { youtubeVideoIdFromUrl } from "../utils";
import { undismissContinueYoutube } from "./useContinueWatchingDismiss";

/** A stream counts as watched once this much of it played... */
export const STREAM_WATCH_MIN_SEC = 20;
/** ...and then reports how far it got at most this often. */
export const STREAM_WATCH_INTERVAL_MS = 30_000;
/**
 * Progress arrives several times a second while a video plays: a longer gap
 * was a pause (or the page asleep), not time watched.
 */
const LIVE_PAUSE_MS = 5000;

export interface WatchedStream {
  url: string;
  title: string;
  channel: string | null;
  channelUrl?: string | null;
  durationSec?: number | null;
  /** A broadcast that is live has no position: only that it was watched. */
  live?: boolean;
}

interface Pending {
  stream: WatchedStream;
  sec: number;
}

/** The live broadcast playing now. */
interface LiveWatch {
  url: string;
  /** When it last reported progress, and how long it has played so far. */
  at: number;
  playedMs: number;
}

/**
 * Records how far the user got in streamed (not downloaded) videos, so
 * Recommended learns from them and leaves them out. Nothing is sent before
 * `STREAM_WATCH_MIN_SEC` (a stream opened and left says little), then at most
 * every `STREAM_WATCH_INTERVAL_MS`, on `flush` (page hidden, another stream)
 * and on `finish`.
 *
 * A live broadcast has no position to keep. Once it has played for
 * `STREAM_WATCH_MIN_SEC` it is reported as watched live, so its recording is
 * not offered in Continue watching afterwards, and again at most every
 * `STREAM_WATCH_INTERVAL_MS` while it plays (a report that failed is made up).
 */
export class StreamWatchReporter {
  private pending: Pending | null = null;
  private lastSentAt = -Infinity;
  private live: LiveWatch | null = null;

  constructor(
    private send: (payload: StreamWatchWrite) => void,
    private now: () => number = () => Date.now()
  ) {}

  report(stream: WatchedStream, sec: number): void {
    if (stream.live) {
      this.reportLive(stream);
      return;
    }
    if (this.live) {
      this.live = null;
      this.lastSentAt = -Infinity;
    }
    if (this.pending && this.pending.stream.url !== stream.url) {
      this.flush();
      this.lastSentAt = -Infinity;
    }
    this.pending = { stream, sec };
    if (
      sec >= STREAM_WATCH_MIN_SEC &&
      this.now() - this.lastSentAt >= STREAM_WATCH_INTERVAL_MS
    ) {
      this.flush();
    }
  }

  private reportLive(stream: WatchedStream): void {
    const now = this.now();
    if (this.live?.url !== stream.url) {
      this.flush();
      this.live = { url: stream.url, at: now, playedMs: 0 };
      this.lastSentAt = -Infinity;
      return;
    }
    const live = this.live;
    if (now - live.at <= LIVE_PAUSE_MS) live.playedMs += now - live.at;
    live.at = now;
    if (
      live.playedMs >= STREAM_WATCH_MIN_SEC * 1000 &&
      now - this.lastSentAt >= STREAM_WATCH_INTERVAL_MS
    ) {
      this.lastSentAt = now;
      this.send(payload(stream, 0, false));
    }
  }

  /** Send the position not sent yet, if it counts. */
  flush = (): void => {
    const p = this.pending;
    this.pending = null;
    if (!p || p.sec < STREAM_WATCH_MIN_SEC) return;
    this.lastSentAt = this.now();
    this.send(payload(p.stream, p.sec, false));
  };

  /** The stream played to its end. */
  finish(stream: WatchedStream): void {
    if (stream.live) return;
    const sec = this.pending?.stream.url === stream.url ? this.pending.sec : 0;
    this.pending = null;
    this.lastSentAt = this.now();
    this.send(payload(stream, Math.max(sec, stream.durationSec ?? 0), true));
  }
}

function payload(
  stream: WatchedStream,
  sec: number,
  finished: boolean
): StreamWatchWrite {
  return {
    url: stream.url,
    title: stream.title || null,
    channel: stream.channel,
    channel_url: stream.channelUrl ?? null,
    position_sec: Math.max(0, sec),
    duration_sec:
      stream.durationSec && stream.durationSec > 0 ? stream.durationSec : null,
    finished,
    live: Boolean(stream.live),
  };
}

/** The app's one reporter; flushes when the page is hidden or closed. */
export function useStreamWatchReporter(): StreamWatchReporter {
  const [reporter] = useState(
    () =>
      new StreamWatchReporter((body) => {
        // Resuming a stream (≥30s) brings it back to Continue watching.
        const ytId = youtubeVideoIdFromUrl(body.url);
        if (ytId && body.position_sec >= 30) undismissContinueYoutube(ytId);
        void api.recordStreamWatch(body).catch(() => undefined);
      })
  );
  useEffect(() => {
    const onHide = () => {
      if (document.visibilityState === "hidden") reporter.flush();
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", reporter.flush);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", reporter.flush);
      reporter.flush();
    };
  }, [reporter]);
  return reporter;
}
