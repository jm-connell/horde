/** Copy for the Backup section: modes, size estimates and restore reasons. */

import { downloadErrorLabel } from "../../../downloadErrors";
import { parseApiDate } from "../../../utils";
import type {
  BackupCounts,
  BackupEstimate,
  BackupMode,
  ModeEstimate,
  RestoreReason,
  RestoreReportItem,
} from "../../../types";

const MODE_LABELS: Record<BackupMode, string> = {
  none: "No videos",
  unrecoverable: "Only videos that can't be downloaded again",
  all: "All videos",
};

export function formatModeLabel(mode: BackupMode): string {
  return MODE_LABELS[mode];
}

const UNITS = ["B", "KB", "MB", "GB", "TB", "PB"];

/** Decimal units (1 MB = 1,000,000 bytes), as disks are sold. */
export function formatBackupSize(bytes: number): string {
  let value = Math.max(0, bytes);
  let i = 0;
  while (value >= 1000 && i < UNITS.length - 1) {
    value /= 1000;
    i += 1;
  }
  const digits = value >= 10 || i === 0 ? 0 : 1;
  return `${value.toFixed(digits)} ${UNITS[i]}`;
}

export function describeEstimate(est: ModeEstimate): string {
  const size = `About ${formatBackupSize(est.bytes)}`;
  if (est.videos === 0) return size;
  const noun = est.videos === 1 ? "video" : "videos";
  return `${size} (${est.videos.toLocaleString("en-US")} ${noun})`;
}

function count(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

/**
 * What "No videos" means for the videos of this library; before the estimate
 * is there, for those of any library.
 */
export function noVideosHint(estimate: BackupEstimate | undefined): string {
  if (!estimate)
    return "A restore downloads them again, except imported files with no link.";
  const lost = estimate.unrecoverable.videos;
  if (lost === 0) return "A restore downloads them again.";
  const rest =
    lost < estimate.all.videos ? " A restore downloads the rest." : "";
  return `Leaves out ${count(lost, "video", "videos")} that can't be downloaded again.${rest}`;
}

/** What a backup brought back: "1,204 videos, 3 accounts and 12 playlists". */
export function describeRestoredCounts(counts: BackupCounts): string {
  return `${count(counts.videos, "video", "videos")}, ${count(
    counts.users,
    "account",
    "accounts"
  )} and ${count(counts.playlists, "playlist", "playlists")}`;
}

/** The Restore finished dialog's question; the size is left out when unknown. */
export function queueAllPrompt(videos: number, bytes: number): string {
  const size = bytes > 0 ? ` (about ${formatBackupSize(bytes)})` : "";
  const ask = videos === 1 ? "Queue it?" : "Queue them all?";
  return `${count(videos, "video", "videos")} can be downloaded again${size}. ${ask}`;
}

const REASON_TITLES: Record<RestoreReason, string> = {
  unrecoverable: "Can't be downloaded again",
  not_queued: "Not queued",
  downloading: "Downloading",
  failed: "Download failed",
};

/** The short name of a report group (the filter chips). */
export function restoreReasonTitle(reason: RestoreReason): string {
  return REASON_TITLES[reason];
}

export function restoreReasonLabel(
  reason: RestoreReason,
  error?: string | null
): string {
  const title = REASON_TITLES[reason];
  if (reason === "unrecoverable")
    return `${title}: imported file, not in the backup`;
  return reason === "failed" && error ? `${title}: ${error}` : title;
}

/** A report row's label: a failure by its kind where known, else its message. */
export function reportItemLabel(
  item: Pick<RestoreReportItem, "reason" | "error" | "error_kind">
): string {
  const known = item.error_kind && item.error_kind !== "unknown";
  const detail = known ? downloadErrorLabel(item.error_kind) : item.error;
  return restoreReasonLabel(item.reason, detail);
}

const ZIP_LOCAL_HEADER = 0x04034b50;
/** The first member of a backup made with a passphrase (`archive.py`). */
export const ENCRYPTED_MEMBER = "data.enc";
/** Bytes to read from a file to find its first member's name. */
export const ZIP_SNIFF_BYTES = 1024;

/**
 * The name of a zip's first member, from its local file header; null when the
 * bytes do not start with one. A backup made with a passphrase starts with
 * `data.enc`, so the page can ask for the passphrase before a long upload.
 */
export function zipFirstMemberName(bytes: Uint8Array): string | null {
  if (bytes.length < 30) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (view.getUint32(0, true) !== ZIP_LOCAL_HEADER) return null;
  const length = view.getUint16(26, true);
  if (30 + length > bytes.length) return null;
  return new TextDecoder().decode(bytes.subarray(30, 30 + length));
}

/** Date and time, in the reader's locale. */
export function formatBackupDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = parseApiDate(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/**
 * Whether Horde has restarted: `/api/ping` answers with a new `boot` id. When
 * the id from before is unknown, an answer after the server was seen down.
 */
export function restartedSince(
  before: string | null,
  now: string | undefined,
  sawDown: boolean
): boolean {
  if (before === null) return sawDown && now !== undefined;
  return now !== undefined && now !== before;
}

/** A passphrase is set once it is typed twice the same. */
export function passphraseReady(first: string, second: string): boolean {
  return first.length > 0 && first === second;
}
