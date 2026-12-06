import { useEffect, useState } from "react";
import { api } from "../api";
import { getItem, removeItem, setItem } from "../storage";
import type { StreamWatchWrite } from "../types";
import { youtubeVideoIdFromUrl } from "../utils";
import { undismissContinueYoutube } from "./useContinueWatchingDismiss";

/** A stream counts as watched once this much of it played... */
export const STREAM_WATCH_MIN_SEC = 20;
/** ...and then reports how far it got at most this often. */
export const STREAM_WATCH_INTERVAL_MS = 30_000;
/** The stream this tab's playback began on live, kept across a reload. */
const BEGAN_LIVE_KEY = "horde.streamBeganLive";

export interface WatchedStream {
  url: string;
  title: string;
  channel: string | null;
  channelUrl?: string | null;
  durationSec?: number | null;
  /** Live broadcasts are not recorded. */
  live?: boolean;
}

interface Pending {
  stream: WatchedStream;
  sec: number;
}

/**
 * Records how far the user got in streamed (not downloaded) videos, so
 * Recommended learns from them and leaves them out. Nothing is sent before
 * `STREAM_WATCH_MIN_SEC` (a stream opened and left says little), then at most
 * every `STREAM_WATCH_INTERVAL_MS`, on `flush` (page hidden, another stream)
 * and on `finish`.
 *
 * A live broadcast is not recorded. Its video goes on as a recording once the
 * broadcast ends, and a page that was showing it live loads that recording by
 * itself when it reads the details again (the mini player is expanded, the
 * connection comes back, the page is reloaded). Whoever tuned in live did not
 * open a finished stream, so from then on that playback is reported as one
 * that began live (`began_live`), which keeps it out of Continue watching. It
 * lasts until `end`: the stream is closed, something else plays, or the
 * finished stream is opened from a link.
 */
export class StreamWatchReporter {
  private pending: Pending | null = null;
  private lastSentAt = -Infinity;

  constructor(
    private send: (payload: StreamWatchWrite) => void,
    private now: () => number = () => Date.now(),
    /** The stream whose playback began while it was live (its URL). */
    private liveUrl: string | null = null,
    /** Keeps `liveUrl` for a reload of the page (null: forget it). */
    private remember: (url: string | null) => void = () => undefined
  ) {}

  /** Whether the playback of the stream at `url` began while it was live. */
  beganLive(url: string): boolean {
    return this.liveUrl === url;
  }

  report(stream: WatchedStream, sec: number): void {
    if (this.pending && this.pending.stream.url !== stream.url) {
      this.flush();
      this.lastSentAt = -Infinity;
    }
    if (this.liveUrl !== stream.url) {
      this.setLiveUrl(stream.live ? stream.url : null);
    }
    if (stream.live) return;
    this.pending = { stream, sec };
    if (
      sec >= STREAM_WATCH_MIN_SEC &&
      this.now() - this.lastSentAt >= STREAM_WATCH_INTERVAL_MS
    ) {
      this.flush();
    }
  }

  /** Send the position not sent yet, if it counts. */
  flush = (): void => {
    const p = this.pending;
    this.pending = null;
    if (!p || p.sec < STREAM_WATCH_MIN_SEC) return;
    this.lastSentAt = this.now();
    this.send(payload(p.stream, p.sec, false, this.beganLive(p.stream.url)));
  };

  /** The stream played to its end. */
  finish(stream: WatchedStream): void {
    if (stream.live) return;
    const sec = this.pending?.stream.url === stream.url ? this.pending.sec : 0;
    this.pending = null;
    this.lastSentAt = this.now();
    this.send(
      payload(
        stream,
        Math.max(sec, stream.durationSec ?? 0),
        true,
        this.beganLive(stream.url)
      )
    );
  }

  /**
   * The playback of the stream at `url` is over: closed, replaced, or opened
   * anew as the finished stream it is by now.
   */
  end(url: string | undefined): void {
    this.flush();
    if (url && this.liveUrl === url) this.setLiveUrl(null);
  }

  private setLiveUrl(url: string | null): void {
    if (this.liveUrl === url) return;
    this.liveUrl = url;
    this.remember(url);
  }
}

function payload(
  stream: WatchedStream,
  sec: number,
  finished: boolean,
  beganLive: boolean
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
    began_live: beganLive,
  };
}

/**
 * The stream this tab was showing live before the page loaded, when the page
 * loading is that stream's watch page: a reload, or a tab the browser had put
 * to sleep, goes on with the playback that began live. Loaded anywhere else,
 * the tab starts afresh.
 */
function beganLiveBeforeReload(): string | null {
  const url = getItem(BEGAN_LIVE_KEY, "session");
  const here = window.location.pathname.endsWith("/watch")
    ? new URLSearchParams(window.location.search).get("url")?.trim()
    : null;
  if (url && url === here) return url;
  removeItem(BEGAN_LIVE_KEY, "session");
  return null;
}

function rememberBeganLive(url: string | null): void {
  if (url) setItem(BEGAN_LIVE_KEY, url, "session");
  else removeItem(BEGAN_LIVE_KEY, "session");
}

/** The app's one reporter; flushes when the page is hidden or closed. */
export function useStreamWatchReporter(): StreamWatchReporter {
  const [reporter] = useState(
    () =>
      new StreamWatchReporter(
        (body) => {
          // Resuming a stream (≥30s) brings it back to Continue watching.
          const ytId = youtubeVideoIdFromUrl(body.url);
          if (ytId && body.position_sec >= 30 && !body.began_live) {
            undismissContinueYoutube(ytId);
          }
          void api.recordStreamWatch(body).catch(() => undefined);
        },
        undefined,
        beganLiveBeforeReload(),
        rememberBeganLive
      )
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
