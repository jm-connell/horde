/** Shared copy for classified download / yt-dlp failures. */

import { ApiError } from "./api/client";
import { formatTimestamp, parseApiDate } from "./utils";

export type DownloadErrorKind =
  | "members"
  | "bot"
  | "pot"
  | "cookies"
  | "rate_limit"
  | "unavailable"
  | "postprocess"
  | "disk_full"
  | "network"
  | "cancelled"
  | "unknown";

const LABELS: Record<string, string> = {
  members: "Members-only",
  bot: "Bot check",
  pot: "PO token",
  cookies: "Age-restricted / private",
  rate_limit: "Rate limited",
  unavailable: "Unavailable",
  postprocess: "Post-process failed",
  disk_full: "Disk full",
  network: "Can’t reach site",
  cancelled: "Cancelled",
  unknown: "Failed",
};

// Not for a refusal (bot, pot, rate_limit): the server's message says what to do,
// which depends on whether the PO token provider answers.
const HINTS: Record<string, string> = {
  members:
    "Member videos can’t be downloaded without a signed-in account that has membership.",
  cookies:
    "Horde retries this video with cookies after an anonymous block. If it still failed, the signed-in account does not have access.",
  unavailable:
    "The video may be gone or blocked in the server's country, or the link is not one to a video.",
  postprocess:
    "Check that ffmpeg is installed on the server and the disk is writable, then retry.",
  disk_full:
    "Free up space or raise the library limit (Settings → System), then retry.",
  network:
    "The server has no route to the site. Check its internet connection, DNS, and any proxy or VPN.",
};

export function downloadErrorLabel(kind: string | null | undefined): string {
  if (!kind) return LABELS.unknown;
  return LABELS[kind] ?? LABELS.unknown;
}

/** The site's answer about the video itself, which asking again does not change. */
const FINAL = new Set(["members", "cookies", "unavailable"]);

/** Whether reading a link again may work after it failed with `err`. */
export function canRetryLookup(err: unknown): boolean {
  if (!(err instanceof ApiError)) return true;
  if (err.errorKind) return !FINAL.has(err.errorKind);
  // Without a kind it is a link Horde does not take, or a busy server.
  return err.status === 0 || err.status >= 429;
}

export function downloadErrorHint(
  kind: string | null | undefined
): string | null {
  if (!kind) return null;
  return HINTS[kind] ?? null;
}

export function downloadErrorToast(
  kind: string | null | undefined,
  message: string | null | undefined
): string {
  if (kind === "cancelled") return "Cancelled";
  const label = downloadErrorLabel(kind);
  const msg = (message || "").trim();
  if (!msg)
    return label === "Failed" ? "Download failed" : `Download failed: ${label}`;
  if (kind && kind !== "unknown") {
    return `${label}: ${msg}`;
  }
  return msg || "Download failed";
}

export function extractFailureCopy(failure: {
  message: string;
  target?: string | null;
  title?: string | null;
  channel?: string | null;
}): { target: string | null; message: string; details: string | null } {
  const target = (failure.target || "").trim() || null;
  let message = failure.message || "";
  if (target) {
    const suffix = ` On: ${target}`;
    if (message.endsWith(suffix)) {
      message = message.slice(0, -suffix.length).trimEnd();
    }
  }
  // Title and channel, unless the target already names them.
  const details =
    [failure.title, failure.channel]
      .map((part) => (part || "").trim())
      .filter((part) => part && !target?.includes(part))
      .join(" · ") || null;
  return { target, message, details };
}

/** "Retrying in 41:52" until `retryAt` (an API timestamp), then "Retrying now". */
export function retryCountdown(retryAt: string, nowMs: number): string | null {
  const end = parseApiDate(retryAt).getTime();
  if (Number.isNaN(end)) return null;
  const left = Math.ceil((end - nowMs) / 1000);
  return left > 0 ? `Retrying in ${formatTimestamp(left)}` : "Retrying now";
}
