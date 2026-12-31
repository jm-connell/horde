/** What came of a metadata resync, in words. */

import { videoCount } from "./trash";
import type { MetadataSyncStatus } from "./types";

const REASONS: Record<string, string> = {
  bot: "YouTube is refusing this server for now",
  pot: "YouTube is refusing this server for now",
  rate_limit: "the site is refusing this server for now",
  network: "the site did not answer",
  unavailable: "it is no longer available there",
  members: "it is for members only",
  cookies: "it is private or age-restricted",
};

function reasonOf(status: MetadataSyncStatus): string {
  const known = REASONS[status.last_error_kind ?? ""];
  if (known) return known;
  const raw = (status.last_error ?? "").replace(/^ERROR:\s*/, "").trim();
  return raw.slice(0, 160) || "the server log has the details";
}

export function metadataSyncSummary(status: MetadataSyncStatus): string {
  const { done, failed, skipped } = status;
  const parts: string[] = [];
  if (done) parts.push(`Synced ${videoCount(done)}`);
  if (failed) {
    const before = failed > 1 ? ", last error: " : ": ";
    parts.push(
      `Could not sync ${videoCount(failed)}${before}${reasonOf(status)}`
    );
  }
  if (skipped) {
    parts.push(`Skipped ${videoCount(skipped)} without a source link`);
  }
  // A server that restarted half way knows nothing of it any more.
  return parts.join(". ") || "The metadata sync did not finish";
}
