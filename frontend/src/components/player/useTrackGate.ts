import { useCallback, useState } from "react";
import { flushSync } from "react-dom";

/**
 * Keeps subtitle <track>s out of the <video> until its file has loaded. iOS 27
 * refuses a file of any codec (MEDIA_ERR_SRC_NOT_SUPPORTED) when an English
 * track is already in the element as the file starts to load, and plays it when
 * the track comes after `loadedmetadata` (#264; video.js #9648).
 */
export function useTrackGate() {
  /** The file whose metadata is in: only its tracks may be rendered. */
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  /** Before loading into the element by hand: take the tracks out at once. */
  const dropTracks = useCallback(() => flushSync(() => setLoadedSrc(null)), []);
  return { loadedSrc, setLoadedSrc, dropTracks };
}
