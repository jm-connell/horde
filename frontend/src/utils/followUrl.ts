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
  const text = raw.trim();
  if (!text) return null;
  let url: URL;
  try {
    url = new URL(
      /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`
    );
  } catch {
    return null;
  }
  const host = url.hostname.toLowerCase().replace(/^(www|m)\./, "");
  if (!host) return null;
  const parts = url.pathname.split("/").filter(Boolean);
  while (
    parts.length > 1 &&
    TAB_SUFFIXES.has(parts[parts.length - 1].toLowerCase())
  ) {
    parts.pop();
  }
  const path = parts
    .map((p) => (p.startsWith("@") ? p.toLowerCase() : p))
    .join("/");
  return `https://${host}${path ? `/${path}` : ""}`;
}

/**
 * Identity keys for a channel URL, mirroring the backend alias rule: the
 * normalised URL itself, plus the `@handle`, `/channel/<id>`, or legacy
 * `/c/` / `/user/` slug it carries, when present. Empty when the URL does
 * not parse.
 */
export function channelIdentityKeys(url: string): Set<string> {
  const norm = normalizeChannelUrl(url);
  if (!norm) return new Set();
  const keys = new Set<string>([`url:${norm}`]);
  const parts = new URL(norm).pathname.split("/").filter(Boolean);
  if (parts.length === 0) return keys;
  if (parts[0].startsWith("@")) {
    keys.add(`handle:${parts[0].toLowerCase()}`);
  } else if (parts[0].toLowerCase() === "channel" && parts.length >= 2) {
    keys.add(`id:${parts[1]}`);
  } else if (
    (parts[0].toLowerCase() === "c" || parts[0].toLowerCase() === "user") &&
    parts.length >= 2
  ) {
    keys.add(`${parts[0].toLowerCase()}:${parts[1].toLowerCase()}`);
  }
  return keys;
}

/**
 * Whether two channel URLs address the same channel, mirroring the backend
 * alias rule: identical identity keys match outright; otherwise a handle URL
 * and a `/channel/<id>` URL match only when neither side contradicts the
 * other on handle or id and the channel names agree (case-insensitively).
 */
export function sameChannelUrl(
  aUrl: string | null | undefined,
  aName: string | null | undefined,
  bUrl: string | null | undefined,
  bName: string | null | undefined
): boolean {
  const aKeys = aUrl?.trim() ? channelIdentityKeys(aUrl) : new Set<string>();
  const bKeys = bUrl?.trim() ? channelIdentityKeys(bUrl) : new Set<string>();
  if (aKeys.size === 0 || bKeys.size === 0) return false;
  for (const key of aKeys) {
    if (bKeys.has(key)) return true;
  }
  const aHandles = [...aKeys].filter((key) => key.startsWith("handle:"));
  const bHandles = [...bKeys].filter((key) => key.startsWith("handle:"));
  const aIds = [...aKeys].filter((key) => key.startsWith("id:"));
  const bIds = [...bKeys].filter((key) => key.startsWith("id:"));
  const setsDiffer = (xs: string[], ys: string[]) =>
    xs.length !== ys.length || xs.some((x) => !ys.includes(x));
  if (
    aHandles.length > 0 &&
    bHandles.length > 0 &&
    setsDiffer(aHandles, bHandles)
  )
    return false;
  if (aIds.length > 0 && bIds.length > 0 && setsDiffer(aIds, bIds))
    return false;
  const aNameNorm = aName?.trim().toLowerCase() ?? "";
  const bNameNorm = bName?.trim().toLowerCase() ?? "";
  if (!aNameNorm || !bNameNorm || aNameNorm !== bNameNorm) return false;
  return (
    (aHandles.length > 0 && bIds.length > 0) ||
    (aIds.length > 0 && bHandles.length > 0)
  );
}

export function isYoutubeChannelUrl(raw: string | null | undefined): boolean {
  if (!raw) return false;
  const norm = normalizeChannelUrl(raw);
  if (!norm) return false;
  const host = new URL(norm).hostname;
  return host === "youtube.com" || host.endsWith(".youtube.com");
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
