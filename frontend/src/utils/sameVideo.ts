import { extractYouTubeId } from "../hooks/useSponsorBlock";

/**
 * Whether two links open the same video. The server stores a download's link
 * tidied up, so a short or timestamped YouTube link differs from the page's.
 */
export function sameVideo(
  a: string | null | undefined,
  b: string | null | undefined
): boolean {
  if (!a || !b) return false;
  if (a === b) return true;
  const id = extractYouTubeId(a, "");
  return id !== null && id === extractYouTubeId(b, "");
}
