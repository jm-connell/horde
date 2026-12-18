import type { ChannelFeedEntry } from "../types";

/**
 * Where an entry of a channel feed (or a stream's related list) opens: the
 * library watch page when it is downloaded, else the stream watch page.
 */
export function watchHref(
  entry: ChannelFeedEntry,
  channelName: string
): string | null {
  if (entry.in_library && entry.video_id != null) {
    return `/watch/${entry.video_id}`;
  }
  if (entry.url) {
    const qs = new URLSearchParams();
    qs.set("url", entry.url);
    if (channelName) qs.set("channel", channelName);
    return `/watch?${qs.toString()}`;
  }
  return null;
}

/** The video link a stream watch href (`/watch?url=…`) opens, else null. */
export function streamUrlFromHref(
  href: string | null | undefined
): string | null {
  if (!href?.startsWith("/watch?")) return null;
  return new URLSearchParams(href.slice("/watch?".length)).get("url") || null;
}

/**
 * What a watch href opens, as the watch page's player names it
 * (`data-watch-player`): a library video's id, or a stream's link.
 */
export function watchKey(href: string): string | null {
  const id = /^\/watch\/(-?\d+)(?:[?#]|$)/.exec(href)?.[1];
  return id ?? streamUrlFromHref(href);
}
