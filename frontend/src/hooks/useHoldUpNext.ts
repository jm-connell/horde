import { useEffect } from "react";
import { usePlaybackActions } from "../context/PlaybackContext";

/** While mounted, the next video does not start by itself: it would take the
 *  page along, and with it what is being filled in there. */
export function useHoldUpNext(): void {
  const { holdUpNext } = usePlaybackActions();
  useEffect(() => holdUpNext(), [holdUpNext]);
}
