import type { MouseEvent } from "react";

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || seconds < 0) return "";
  return formatTimestamp(seconds);
}

export function formatTimestamp(seconds: number): string {
  const total = Math.floor(Math.max(0, seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => n.toString().padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

export function parseTimestampToSeconds(
  h: string | undefined,
  min: string,
  sec: string
): number {
  return (
    (h ? parseInt(h, 10) * 3600 : 0) +
    parseInt(min, 10) * 60 +
    parseInt(sec, 10)
  );
}

// Inline timestamps in description text (H:MM:SS or MM:SS).
export const TIMESTAMP_INLINE_RE =
  /(?<!\d)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?!\d)/g;

export function parseInlineTimestamp(match: RegExpExecArray): number {
  const [, h, min, sec] = match;
  return parseTimestampToSeconds(h, min, sec);
}

export interface Chapter {
  startSec: number;
  title: string;
}

const CHAPTER_LINE_RE =
  /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\s*[-–—|·•:→]?\s*)(.+)/;

export function parseChapters(
  description: string | null | undefined
): Chapter[] {
  if (!description) return [];
  const chapters: Chapter[] = [];
  for (const rawLine of description.split("\n")) {
    const line = rawLine.trim();
    if (!line) continue;
    const m = line.match(CHAPTER_LINE_RE);
    if (!m) continue;
    const [, h, min, sec, rest] = m;
    const secs = parseTimestampToSeconds(h, min, sec);
    const title = rest.trim().replace(/^\((.+)\)$/, "$1");
    if (title) chapters.push({ startSec: secs, title });
  }
  if (chapters.length < 2) return [];
  // Chapters must be in strictly ascending order to be valid
  for (let i = 1; i < chapters.length; i++) {
    if (chapters[i].startSec <= chapters[i - 1].startSec) return [];
  }
  return chapters;
}

export function chaptersFromApi(
  rows: { start_sec: number; title: string }[] | null | undefined
): Chapter[] {
  if (!rows || rows.length < 2) return [];
  const out: Chapter[] = [];
  for (const row of rows) {
    const startSec = Number(row.start_sec);
    const title = String(row.title || "").trim();
    if (!title || !Number.isFinite(startSec) || startSec < 0) continue;
    out.push({ startSec, title });
  }
  if (out.length < 2) return [];
  for (let i = 1; i < out.length; i++) {
    if (out[i].startSec <= out[i - 1].startSec) return [];
  }
  return out;
}

export function resolveLibraryChapters(video: {
  description?: string | null;
  chapters?: { start_sec: number; title: string }[] | null;
}): Chapter[] {
  const fromApi = chaptersFromApi(video.chapters);
  if (fromApi.length) return fromApi;
  return parseChapters(video.description ?? null);
}

/** Remove chapter timestamp lines from description when chapters are shown separately. */
export function stripChapterLines(
  description: string | null | undefined
): string {
  if (!description) return "";
  if (parseChapters(description).length === 0) return description;
  const lines = description.split("\n");
  const kept: string[] = [];
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (line && CHAPTER_LINE_RE.test(line)) continue;
    kept.push(rawLine);
  }
  return kept
    .join("\n")
    .replace(/^\n+|\n+$/g, "")
    .replace(/\n{3,}/g, "\n\n");
}

/** Percent for a live download; prefer bytes over a possibly-stale progress field. */
export function downloadProgressPercent(
  progress: number | undefined,
  downloaded?: number | null,
  total?: number | null
): number {
  if (total && total > 0 && downloaded != null && downloaded >= 0) {
    return Math.min(100, Math.max(0, Math.round((downloaded / total) * 100)));
  }
  return Math.min(100, Math.max(0, Math.round(progress ?? 0)));
}

const DOWNLOAD_STAGE_LABELS: Record<string, string> = {
  merging: "Merging…",
  encoding_audio: "Encoding audio…",
  remuxing: "Remuxing…",
  transcoding: "Transcoding…",
  normalizing: "Normalizing…",
};

/** Queue / watch-page label while a download is in post-download work. */
export function downloadProcessingLabel(stage?: string | null): string {
  if (stage && DOWNLOAD_STAGE_LABELS[stage]) {
    return DOWNLOAD_STAGE_LABELS[stage];
  }
  return "Processing…";
}

export function formatSize(bytes: number | null): string {
  if (!bytes) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  return `${value.toFixed(value >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

/** Format OpenRouter usage cost in USD (credits ≈ dollars). */
export function formatUsdCost(cost: number | null | undefined): string {
  if (cost == null || Number.isNaN(cost) || cost < 0) return "";
  if (cost === 0) return "$0";
  if (cost < 0.0001) return "<$0.0001";
  if (cost < 0.01) return `$${cost.toFixed(4)}`;
  if (cost < 1) return `$${cost.toFixed(3)}`;
  return `$${cost.toFixed(2)}`;
}

function formatUsdPerMillionAmount(n: number): string {
  if (!Number.isFinite(n) || n < 0) return "";
  if (n === 0) return "$0";
  if (n < 0.01) {
    const trimmed = n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
    return `$${trimmed}`;
  }
  return `$${n.toFixed(2)}`;
}

/** Format OpenRouter list prices as "in / out" USD per 1M tokens. */
export function formatOpenRouterPerMillion(
  promptPerMillion?: number | null,
  completionPerMillion?: number | null
): string {
  if (promptPerMillion == null && completionPerMillion == null) return "";
  const input = promptPerMillion ?? 0;
  const output = completionPerMillion ?? 0;
  if (input === 0 && output === 0) return "Free";
  const inLabel = formatUsdPerMillionAmount(input);
  const outLabel = formatUsdPerMillionAmount(output);
  if (!inLabel || !outLabel) return inLabel || outLabel;
  return `${inLabel} / ${outLabel}`;
}

interface LangTrack {
  lang: string;
}

// Keep one track per base language so variants (en, en-orig, en-US) don't show
// as duplicate CC options. The original lang string is preserved for the URL.
export function dedupeSubtitleTracks<T extends LangTrack>(tracks: T[]): T[] {
  const byBase = new Map<string, T>();
  for (const track of tracks) {
    const base = track.lang.split("-")[0].toLowerCase();
    const existing = byBase.get(base);
    if (!existing || track.lang.toLowerCase() === base) {
      byBase.set(base, track);
    }
  }
  return Array.from(byBase.values());
}

export function formatResolution(height: number | null): string {
  if (!height || height <= 0) return "";
  if (height >= 2160) return "4K";
  if (height >= 1440) return "1440p";
  if (height >= 1080) return "1080p";
  if (height >= 720) return "720p";
  if (height >= 480) return "480p";
  if (height >= 360) return "360p";
  return `${height}p`;
}

/** Quiet Watch-page label for in-flight post-download work. */
export function watchProcessingLabel(opts: {
  processing_summary?: boolean;
  processing_sprites?: boolean;
  processing_chapters?: boolean;
}): string | null {
  const parts: string[] = [];
  if (opts.processing_summary) parts.push("summary");
  if (opts.processing_chapters) parts.push("chapters");
  if (opts.processing_sprites) parts.push("previews");
  return parts.length ? parts.join(", ") : null;
}

/** Parse API datetimes; treat timezone-less ISO as UTC (SQLite/FastAPI often omit Z). */
export function parseApiDate(iso: string): Date {
  const trimmed = iso.trim();
  if (
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(trimmed) &&
    !/[zZ]|[+-]\d{2}:?\d{2}$/.test(trimmed)
  ) {
    return new Date(`${trimmed}Z`);
  }
  return new Date(trimmed);
}

// Kept, because making one takes longer than drawing a whole video card.
const DATE_FORMAT = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
});

export function formatDate(iso: string | null): string {
  if (!iso) return "";
  const d = parseApiDate(iso);
  return Number.isNaN(d.getTime()) ? "" : DATE_FORMAT.format(d);
}

const RELATIVE_AGO_RE =
  /^(?:just now|\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago)$/i;
const YEAR_ONLY_RE = /^\d{4}$/;
const YEAR_MONTH_RE = /^[A-Za-z]{3,9}\s+\d{4}$/;

/** A publish time given only as YouTube's wording or a year (no real day). */
function isApproximatePublished(s: string): boolean {
  return (
    YEAR_ONLY_RE.test(s) || RELATIVE_AGO_RE.test(s) || YEAR_MONTH_RE.test(s)
  );
}

/**
 * YouTube-style label when the source gives one ('3 years ago'); otherwise a
 * full date becomes '3h ago' / '2d ago', a year or month stays as it is.
 */
export function formatPublishedAt(
  iso: string | null | undefined,
  label?: string | null
): string {
  const trimmedLabel = label?.trim();
  if (trimmedLabel) return trimmedLabel;
  if (!iso) return "";
  const s = iso.trim();
  if (isApproximatePublished(s)) return s;
  return formatRelative(s);
}

/**
 * The calendar date behind formatPublishedAt's relative time, for a tooltip;
 * empty when it showed the source's own wording (there is no day to show).
 */
export function publishedAtTitle(
  iso: string | null | undefined,
  label?: string | null
): string {
  if (label?.trim() || !iso) return "";
  const s = iso.trim();
  return isApproximatePublished(s) ? "" : formatDate(s);
}

/** 1500 → "1.5K", 23000 → "23K", 1_000_000 → "1M". */
export function formatCompactCount(count: number): string {
  const format = (n: number, suffix: string) => {
    const rounded = Math.round(n * 10) / 10;
    const body = Number.isInteger(rounded)
      ? String(rounded)
      : rounded.toFixed(1);
    return `${body}${suffix}`;
  };
  if (count >= 1_000_000_000) return format(count / 1_000_000_000, "B");
  if (count >= 1_000_000) return format(count / 1_000_000, "M");
  if (count >= 1_000) return format(count / 1_000, "K");
  return String(count);
}

export function formatViewCount(count: number | null): string {
  if (count === null || count < 0) return "";
  if (count < 1_000) return `${count} views`;
  return `${formatCompactCount(count)} views`;
}

/** Join card meta tokens with middots, skipping blanks. */
export function joinDotList(
  parts: Array<string | null | undefined | false>
): string {
  return parts
    .filter((p): p is string => typeof p === "string" && p.trim() !== "")
    .join(" · ");
}

/** Compact like ratio label (e.g. "92% liked") when both counts are known. */
export function formatLikeRatio(
  likes: number | null | undefined,
  dislikes: number | null | undefined
): string {
  if (likes == null || dislikes == null) return "";
  if (likes < 0 || dislikes < 0) return "";
  const total = likes + dislikes;
  if (total <= 0) return "";
  return `${Math.round((likes / total) * 100)}% liked`;
}

const YOUTUBE_VIDEO_ID_RE = /^[\w-]{11}$/;
const YTIMG_ID_RE = /ytimg\.com\/vi(?:_webp)?\/([\w-]{11})\//i;

/** Extract an 11-char YouTube video id from a watch URL, ytimg URL, or raw id. */
export function youtubeVideoIdFromUrl(url?: string | null): string | null {
  const raw = url?.trim() ?? "";
  if (!raw) return null;
  if (YOUTUBE_VIDEO_ID_RE.test(raw)) return raw;
  const img = raw.match(YTIMG_ID_RE);
  if (img) return img[1];
  try {
    const href = raw.startsWith("//") ? `https:${raw}` : raw;
    const parsed = new URL(href);
    const host = parsed.hostname.replace(/^www\./, "");
    if (host === "youtu.be") {
      const id = parsed.pathname.split("/").filter(Boolean)[0] ?? "";
      return YOUTUBE_VIDEO_ID_RE.test(id) ? id : null;
    }
    if (host === "youtube.com" || host.endsWith(".youtube.com")) {
      const v = parsed.searchParams.get("v");
      if (v && YOUTUBE_VIDEO_ID_RE.test(v)) return v;
      const parts = parsed.pathname.split("/").filter(Boolean);
      if (
        parts.length >= 2 &&
        ["embed", "shorts", "live", "v"].includes(parts[0]) &&
        YOUTUBE_VIDEO_ID_RE.test(parts[1])
      ) {
        return parts[1];
      }
    }
  } catch {
    /* not a URL */
  }
  return null;
}

export function youtubeThumbnailUrl(
  videoId: string | null | undefined,
  thumbnailUrl?: string | null
): string | null {
  const raw = thumbnailUrl?.trim();
  if (raw) {
    if (raw.startsWith("//")) return `https:${raw}`;
    if (raw.startsWith("http")) return raw;
  }
  const id = youtubeVideoIdFromUrl(videoId);
  if (id) return `https://i.ytimg.com/vi/${id}/mqdefault.jpg`;
  return null;
}

/** Medium CDN thumb (~320×180) for small list tiles — avoids downscaling maxres. */
export function youtubeListThumbnailUrl(
  videoId: string | null | undefined,
  thumbnailUrl?: string | null
): string | null {
  const id =
    youtubeVideoIdFromUrl(videoId) ?? youtubeVideoIdFromUrl(thumbnailUrl);
  if (id) return `https://i.ytimg.com/vi/${id}/mqdefault.jpg`;
  return youtubeThumbnailUrl(videoId, thumbnailUrl);
}

export function formatRelative(iso: string | null): string {
  if (!iso) return "";
  const d = parseApiDate(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diffSec = Math.round((Date.now() - d.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  const diffMo = Math.floor(diffDay / 30);
  if (diffMo < 12) return `${diffMo}mo ago`;
  return `${Math.floor(diffMo / 12)}y ago`;
}

export { clipboardTextToUrl, readClipboardText } from "./clipboard";

/** Source URL for re-downloading; falls back to YouTube id in the file path. */
export function effectiveSourceUrl(video: {
  source_url: string | null;
  file_path: string;
}): string | null {
  if (video.source_url?.trim()) return video.source_url.trim();
  const match = video.file_path.match(/\[([A-Za-z0-9_-]{11})\]/);
  if (match) return `https://www.youtube.com/watch?v=${match[1]}`;
  return null;
}

export function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (
    from === to ||
    from < 0 ||
    to < 0 ||
    from >= list.length ||
    to >= list.length
  ) {
    return list;
  }
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

/**
 * Ref callback that focuses an element when it mounts. Use instead of the
 * `autoFocus` attribute for fields that appear in response to a user action
 * (rename, add a note, ...). Keep the reference stable (this module-level
 * function) so React only calls it on mount.
 */
export function focusOnMount(el: HTMLElement | null): void {
  el?.focus();
}

/**
 * Click handler for a modal backdrop. Closes only when the backdrop itself was
 * clicked; clicks that bubble up from the dialog (including through React
 * portals) are stopped here so they never reach ancestors of the modal.
 */
export function backdropClick(onClose: () => void) {
  return (e: MouseEvent) => {
    if (e.target === e.currentTarget) onClose();
    else e.stopPropagation();
  };
}

/** Whether a link leads to YouTube (parental controls can hide those). */
export function isYoutubeUrl(url: string | null | undefined): boolean {
  const href = safeHref(url);
  return (
    href !== undefined &&
    /(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com|youtubekids\.com)\.?$/.test(
      new URL(href).hostname
    )
  );
}

/**
 * A URL that is safe to put in `<a href>`: http(s) only. Anything else
 * (`javascript:`, `data:`, malformed input) yields `undefined`, so the link
 * renders without a target. Use this at every sink fed by stored or fetched data.
 */
export function safeHref(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === "http:" || parsed.protocol === "https:"
      ? parsed.href
      : undefined;
  } catch {
    return undefined;
  }
}
