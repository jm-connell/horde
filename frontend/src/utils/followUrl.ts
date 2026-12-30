import type { LiveChannel } from "../types";

const TAB_SUFFIXES = new Set([
  "videos",
  "streams",
  "shorts",
  "live",
  "playlists",
  "featured",
  "about",
  "search",
]);

/**
 * Mirror of the server's channel URL normalisation, so a library channel's
 * `channel_url` can be compared with a follow's `channel_url` (keep the two in
 * step with `normalize_channel_url` in backend/app/services/follows.py): https,
 * lowercase host without `www.` / `m.` or a port, no query, no trailing slash
 * or tab suffix in any case, lowercase `@handle`. Null when not a URL.
 */
export function normalizeChannelUrl(raw: string): string | null {
  let text = raw.trim();
  if (!text) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = `https://${text}`;
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase().replace(/^(www|m)\./, "");
  if (!host) return null;
  // The path as written, like the server: `url.pathname` is percent-encoded,
  // where the capital of a handle like @Ünal is not one any more.
  const path = text.replace(/^[^:]+:\/\/[^/?#]*/, "").split(/[?#]/)[0];
  const parts = path.split("/").filter(Boolean);
  while (
    parts.length > 1 &&
    TAB_SUFFIXES.has(parts[parts.length - 1].toLowerCase())
  ) {
    parts.pop();
  }
  const channel = parts
    .map((p) => (p.startsWith("@") ? p.toLowerCase() : p))
    .join("/");
  return `https://${host}${channel ? `/${channel}` : ""}`;
}

/** Which of a channel's two YouTube addresses a normalized URL is. */
function addressKind(url: string): "handle" | "id" | null {
  const path = new URL(url).pathname;
  if (path.startsWith("/@")) return "handle";
  return path.startsWith("/channel/") ? "id" : null;
}

/**
 * Whether two addresses can be of one channel: they are the same, or one is a
 * `/@handle` and the other a `/channel/UC…`.
 */
export function maybeSameChannel(a: string, b: string): boolean {
  const [one, other] = [normalizeChannelUrl(a), normalizeChannelUrl(b)];
  if (!one || !other) return false;
  if (one === other) return true;
  const kinds = [addressKind(one), addressKind(other)];
  return kinds.includes("handle") && kinds.includes("id");
}

/**
 * The follow of the channel at `url` (normalized): the one saved under that URL,
 * else the only one with the channel's name, when one of the two URLs is its
 * `/@handle` and the other its `/channel/UC…`. Mirrors the server's
 * `follows.channel_keys`.
 */
export function followOf<
  T extends { channel_url: string; channel_name?: string | null },
>(follows: T[], url: string, name: string | null): T | undefined {
  const exact = follows.find((f) => f.channel_url === url);
  if (exact) return exact;
  const wanted = name?.trim().toLowerCase();
  if (!wanted) return undefined;
  const named = follows.filter(
    (f) => f.channel_name?.trim().toLowerCase() === wanted
  );
  if (named.length !== 1) return undefined;
  return maybeSameChannel(url, named[0].channel_url) ? named[0] : undefined;
}

export function isYoutubeChannelUrl(raw: string | null | undefined): boolean {
  if (!raw) return false;
  const norm = normalizeChannelUrl(raw);
  if (!norm) return false;
  const host = new URL(norm).hostname;
  return host === "youtube.com" || host.endsWith(".youtube.com");
}

/** The watch page of a channel's broadcast. */
export function liveHref(item: LiveChannel): string {
  return `/watch?url=${encodeURIComponent(item.watch_url)}&channel=${encodeURIComponent(item.channel_name ?? "")}`;
}

/** A viewer count in short: "950", "1.2K", "2.5M". */
export function formatViewerCount(n: number): string {
  return n >= 1_000_000
    ? `${Math.round(n / 100_000) / 10}M`
    : n >= 1_000
      ? `${Math.round(n / 100) / 10}K`
      : String(n);
}

/** "1.2K watching", or null when the count is unknown. */
export function formatViewers(
  viewers: number | null | undefined
): string | null {
  if (viewers == null || viewers < 0) return null;
  return `${formatViewerCount(viewers)} watching`;
}
