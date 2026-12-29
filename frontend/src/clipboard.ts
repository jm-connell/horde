function stripTrailingUrlPunctuation(url: string): string {
  return url.replace(/[.,;:!?)]+$/, "");
}

/** First URL (or first line) from a clipboard paste. */
export function clipboardTextToUrl(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return "";
  const firstLine = trimmed.split(/\r?\n/, 1)[0]!.trim();
  if (/^https?:\/\//i.test(firstLine)) {
    return stripTrailingUrlPunctuation(firstLine.split(/\s+/, 1)[0]!);
  }
  const match = trimmed.match(/https?:\/\/[^\s<>"']+/i);
  if (!match) return firstLine;
  return stripTrailingUrlPunctuation(match[0]);
}

function urlFromChunk(part: string): string {
  const trimmed = part.trim();
  if (!trimmed) return "";
  if (/^https?:\/\//i.test(trimmed)) {
    return stripTrailingUrlPunctuation(trimmed.split(/\s+/, 1)[0]!);
  }
  const match = trimmed.match(/https?:\/\/[^\s<>"']+/i);
  return match ? stripTrailingUrlPunctuation(match[0]) : "";
}

/** First http(s) link inside arbitrary text (a share message), or "". */
export function firstHttpUrl(text: string): string {
  return urlFromChunk(text);
}

/**
 * Every link of a download paste, split at commas and before each new link.
 * Keeps the full list, unlike clipboardTextToUrl.
 */
export function parseDownloadUrlList(text: string): string[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  const parts = trimmed
    .split(/,|\s+(?=https?:\/\/)/i)
    .map((part) => part.trim())
    .filter(Boolean);
  const urls: string[] = [];
  const seen = new Set<string>();
  for (const part of parts) {
    const url = urlFromChunk(part);
    if (!url || seen.has(url)) continue;
    seen.add(url);
    urls.push(url);
  }
  if (urls.length > 0) return urls;
  const fallback = clipboardTextToUrl(trimmed);
  return fallback ? [fallback] : [];
}

const YOUTUBE_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtu.be",
]);

// Mirror of the server's check (backend/app/services/url_clean.py): YouTube's
// own pages, which are not an old custom channel name (youtube.com/SomeChannel).
const YOUTUBE_PAGE =
  /^(about|account|attribution_link|browse|c|channel|clip|e|embed|explore|feeds?|gaming|hashtag|index|live|logout|movies|oembed|oops|playlist|post|premium|redirect|results|search|shared|shorts|signin|source|storefront|t|trending|upload|user|v|w|watch|watch_popup)$/i;
const CHANNEL_TAB =
  /^(about|community|courses|featured|playlists|podcasts|posts|releases|search|shorts|store|streams|videos)$/;

/** A channel or one of its tabs. `/live` is not: it opens the current broadcast. */
function isChannelPage(host: string, path: string): boolean {
  const [first, ...rest] = decodeURIComponent(path).split("/").filter(Boolean);
  if (!first) return false;
  if (first.startsWith("@")) return first.length > 1 && rest[0] !== "live";
  if (["channel", "c", "user"].includes(first)) {
    return rest.length > 0 && rest[1] !== "live";
  }
  if (host === "music.youtube.com" || YOUTUBE_PAGE.test(first)) return false;
  return !rest[0] || CHANNEL_TAB.test(rest[0]);
}

/** A YouTube channel, by any of its addresses (not its current broadcast). */
export function isYoutubeChannelLink(url: string): boolean {
  if (!isYoutubePlaylistOnlyUrl(url)) return false;
  const parsed = new URL(url.trim());
  return isChannelPage(parsed.hostname.toLowerCase(), parsed.pathname);
}

/** The link in `text`, with its scheme, or null when it is not one. */
export function pastedLink(text: string): string | null {
  const link = text.trim();
  if (/^https?:\/\//i.test(link)) return link;
  return /^((www|m|music)\.)?(youtube\.com|youtu\.be)\//i.test(link)
    ? `https://${link}`
    : null;
}

/** What was typed in the box on the Playlists page: a name, or a link to what. */
export function playlistBoxKind(
  text: string
): "name" | "playlist" | "channel" | "video" {
  const link = pastedLink(text);
  if (!link || !URL.canParse(link)) return "name";
  if (isYoutubeChannelLink(link)) return "channel";
  const { hostname, pathname, searchParams } = new URL(link);
  // Other sites have playlists too, and only reading one tells.
  if (!YOUTUBE_HOSTS.has(hostname.toLowerCase())) return "playlist";
  return searchParams.has("list") || pathname.startsWith("/playlist")
    ? "playlist"
    : "video";
}

/** What a channel link calls the channel, or null for one that has only an id. */
export function channelNameInLink(url: string): string | null {
  const [first = "", second] = decodeURIComponent(new URL(url.trim()).pathname)
    .split("/")
    .filter(Boolean);
  if (first.startsWith("@")) return first.slice(1);
  if (first === "channel") return null;
  return first === "c" || first === "user" ? (second ?? null) : first;
}

/** Playlist or channel page with no watch video id — skip these inside a bulk list. */
export function isYoutubePlaylistOnlyUrl(url: string): boolean {
  try {
    const parsed = new URL(url.trim());
    if (!YOUTUBE_HOSTS.has(parsed.hostname.toLowerCase())) return false;
    const path = parsed.pathname;
    if (parsed.hostname.toLowerCase() === "youtu.be" && path.split("/")[1]) {
      return false;
    }
    if (parsed.searchParams.get("v")) return false;
    for (const prefix of ["/shorts/", "/embed/", "/live/", "/v/"]) {
      if (path.startsWith(prefix) && path.slice(prefix.length).split("/")[0]) {
        return false;
      }
    }
    const normalized = path.replace(/\/+$/, "") || "/";
    if (normalized === "/playlist" || normalized.startsWith("/playlist/")) {
      return true;
    }
    // Channels go through the playlist import too, one job per video (#277).
    if (isChannelPage(parsed.hostname.toLowerCase(), path)) return true;
    return parsed.searchParams.has("list");
  } catch {
    return false;
  }
}

function hrefFromHtml(html: string): string {
  const href = html.match(/href=["'](https?:\/\/[^"']+)["']/i);
  return href?.[1] ?? "";
}

export function clipboardEventToText(
  data: { getData: (type: string) => string } | null | undefined
): string {
  if (!data) return "";
  const plain = data.getData("text/plain") || data.getData("text/uri-list");
  if (plain?.trim()) return plain;
  return hrefFromHtml(data.getData("text/html") ?? "");
}

/**
 * True when this origin can attempt a programmatic clipboard read.
 * False on plain HTTP LAN (typical live Horde) — localhost/HTTPS only.
 */
export function clipboardReadAvailable(
  nav:
    | { clipboard?: { readText?: unknown; read?: unknown } }
    | undefined = typeof navigator === "undefined" ? undefined : navigator
): boolean {
  const clipboard = nav?.clipboard;
  if (!clipboard) return false;
  return (
    typeof clipboard.readText === "function" ||
    typeof clipboard.read === "function"
  );
}

/** Read clipboard text. Returns "" when the API is missing, denied, or empty. */
export async function readClipboardText(): Promise<string> {
  const clipboard =
    typeof navigator === "undefined" ? undefined : navigator.clipboard;
  if (!clipboard) return "";

  let denied = false;
  try {
    if (typeof clipboard.readText === "function") {
      const text = await clipboard.readText();
      if (text?.trim()) return text;
    }
  } catch {
    denied = true;
  }
  if (denied) return "";

  try {
    if (typeof clipboard.read !== "function") return "";
    const items = await clipboard.read();
    for (const item of items) {
      if (item.types.includes("text/plain")) {
        const raw = await (await item.getType("text/plain")).text();
        if (raw.trim()) return raw;
      }
      if (item.types.includes("text/uri-list")) {
        const raw = await (await item.getType("text/uri-list")).text();
        if (raw.trim()) return raw;
      }
      if (item.types.includes("text/html")) {
        const raw = await (await item.getType("text/html")).text();
        const href = hrefFromHtml(raw);
        if (href) return href;
      }
    }
  } catch {
    return "";
  }
  return "";
}

/**
 * Page-level paste should fill the URL field unless the user is typing in
 * another field (or the URL input itself, which already handles native paste).
 */
export function shouldCapturePagePaste(
  target: unknown,
  urlInput: unknown
): boolean {
  if (target && target === urlInput) return false;
  if (!target || typeof target !== "object") return true;
  const el = target as { tagName?: string; isContentEditable?: boolean };
  const tag = el.tagName?.toUpperCase();
  if (tag === "INPUT" && target !== urlInput) return false;
  if (tag === "TEXTAREA") return false;
  if (el.isContentEditable) return false;
  return true;
}

export function execPasteInto(
  el: { focus: () => void; select?: () => void } | null,
  execCommand: (command: string) => boolean = (command) =>
    typeof document !== "undefined" && document.execCommand(command)
): boolean {
  if (!el) return false;
  el.focus();
  el.select?.();
  try {
    return execCommand("paste");
  } catch {
    return false;
  }
}

/**
 * Hint after a Paste click that got no clipboard text.
 * Empty on HTTPS and localhost, where the Clipboard API can run.
 *
 * Chrome, Firefox, and Safari refuse clipboard reads from a button on any
 * other http:// origin (LAN IP, Tailscale name, Docker port). No page script
 * or response header can lift that. Ctrl/Cmd+V and long-press paste still work.
 */
export function insecureClipboardHint(isSecureContext: boolean): string {
  if (isSecureContext) return "";
  return "Paste into the box with Ctrl+V, ⌘V, or a long-press.";
}

/**
 * Paste-button click.
 *
 * On http:// the Clipboard API is missing, so execPaste has to run in this
 * same turn. Current browsers still reject execCommand("paste") for web
 * pages, which is why the button stays empty on a live deploy. Awaiting the
 * Clipboard API before that call would also drop user activation on browsers
 * that do allow the command.
 */
export async function pasteTextFromButtonClick(hooks: {
  clipboardReadAvailable: boolean;
  readClipboard: () => Promise<string>;
  execPaste: () => boolean;
}): Promise<string> {
  if (!hooks.clipboardReadAvailable) {
    hooks.execPaste();
    return "";
  }
  return (await hooks.readClipboard()) ?? "";
}
