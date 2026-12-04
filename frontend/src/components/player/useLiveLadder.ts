import { useEffect, useRef, type MutableRefObject } from "react";
import { api } from "../../api";
import { liveVariantsUrl } from "../../api/urls";
import { distinctQualities, type QualityChoice } from "../videoPlayerQuality";

/** The server answers within 20 s; a lookup stuck in its queue gets this many asks. */
const MAX_ASKS = 3;

/**
 * Qualities the server's playlist lists now that this load of the stream does
 * not and could: on Auto only up to `ceiling` (what the device decodes well),
 * with a picked quality any of them (the menu lists the whole ladder).
 */
export function qualitiesToLoad(
  offered: { width?: number | null; height?: number | null }[],
  loaded: number[],
  choice: QualityChoice,
  ceiling: number
): number[] {
  const limit = choice === "auto" ? ceiling : Infinity;
  return distinctQualities(offered).filter(
    (q) => q <= limit && !loaded.includes(q)
  );
}

/**
 * A live stream starts from YouTube's HLS ladder (up to 1080p) while the server
 * still looks up the 1440p and 2160p formats. Once it has, this loads the
 * stream again where it is playing if the playlist gained qualities this
 * player can use, so Auto can move up to them and the menu lists them. Once
 * per source: a quality the browser then drops (a codec it cannot play) must
 * not start the reload again.
 */
export function useLiveLadder({
  live,
  src,
  shakaReady,
  availableHeights,
  qualityChoiceRef,
  capabilityMaxHeightRef,
  reloadHere,
}: {
  live: boolean;
  src: string;
  shakaReady: boolean;
  availableHeights: number[];
  qualityChoiceRef: MutableRefObject<QualityChoice>;
  capabilityMaxHeightRef: MutableRefObject<number>;
  reloadHere: () => void;
}): void {
  const loadedRef = useRef(availableHeights);
  loadedRef.current = availableHeights;
  const reloadedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (reloadedForRef.current !== src) reloadedForRef.current = null;
    const url = live && shakaReady ? liveVariantsUrl(src) : null;
    if (!url || reloadedForRef.current === src) return;
    const abort = new AbortController();
    void (async () => {
      for (let asks = 0; asks < MAX_ASKS; asks++) {
        let ladder;
        try {
          ladder = await api.getLiveVariants(url, { signal: abort.signal });
        } catch {
          return; // The stream plays on with the ladder it has.
        }
        if (abort.signal.aborted) return;
        if (!ladder.settled) continue;
        const gained = qualitiesToLoad(
          ladder.variants,
          loadedRef.current,
          qualityChoiceRef.current,
          capabilityMaxHeightRef.current
        );
        if (gained.length > 0) {
          reloadedForRef.current = src;
          reloadHere();
        }
        return;
      }
    })();
    return () => abort.abort();
  }, [
    live,
    src,
    shakaReady,
    qualityChoiceRef,
    capabilityMaxHeightRef,
    reloadHere,
  ]);
}
