import { useEffect, useRef, type MutableRefObject } from "react";
import { api } from "../../api";
import { liveVariantsUrl } from "../../api/urls";
import type { StreamQualityState } from "../../hooks/useShakaDash";
import {
  probeDecodeSupport,
  type DecodeSupport,
} from "../../utils/decodeCapability";
import { distinctQualities, type QualityChoice } from "../videoPlayerQuality";

/** The server answers within 20 s; a lookup stuck in its queue gets this many asks. */
const MAX_ASKS = 3;

/** The video qualities an HLS master playlist lists, highest first. */
export function masterPlaylistQualities(master: string): number[] {
  const sizes: { width: number; height: number }[] = [];
  for (const [, width, height] of master.matchAll(
    /^#EXT-X-STREAM-INF:.*\bRESOLUTION=(\d+)x(\d+)/gm
  )) {
    sizes.push({ width: Number(width), height: Number(height) });
  }
  return distinctQualities(sizes);
}

/**
 * The highest quality worth loading a grown ladder for. On Auto, what the
 * device decodes well (`ceiling`). With a picked quality, what the browser
 * can decode at all, so the menu lists it: the qualities a live ladder gains
 * are VP9 only.
 */
export function ladderLimit(
  choice: QualityChoice,
  ceiling: number,
  caps: Pick<DecodeSupport, "vp9Supported" | "maxSupportedHeight">
): number {
  if (choice === "auto") return ceiling;
  return caps.vp9Supported ? caps.maxSupportedHeight : 0;
}

/**
 * Qualities up to `limit` that the server's playlist lists now and the one
 * this player loaded (`listed`) did not. Compared with the playlist, not with
 * the player's tracks: a quality the browser dropped on load would otherwise
 * ask for the reload again. Nothing when `listed` is unknown.
 */
export function qualitiesToLoad(
  offered: { width?: number | null; height?: number | null }[],
  listed: number[],
  limit: number
): number[] {
  if (listed.length === 0) return [];
  return distinctQualities(offered).filter(
    (q) => q <= limit && !listed.includes(q)
  );
}

/**
 * A live stream starts from YouTube's HLS ladder (up to 1080p) while the server
 * still looks up the 1440p and 2160p formats. Once it has, this loads the
 * stream again where it is playing if the playlist gained qualities this
 * player can use, so Auto can move up to them and the menu lists them. At
 * most once per source.
 */
export function useLiveLadder({
  live,
  src,
  shakaReady,
  streamStateRef,
  qualityChoiceRef,
  capabilityMaxHeightRef,
  loadGrownLadder,
}: {
  live: boolean;
  src: string;
  shakaReady: boolean;
  streamStateRef: MutableRefObject<StreamQualityState>;
  qualityChoiceRef: MutableRefObject<QualityChoice>;
  capabilityMaxHeightRef: MutableRefObject<number>;
  loadGrownLadder: () => void;
}): void {
  const reloadedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (reloadedForRef.current !== src) reloadedForRef.current = null;
    const url = live && shakaReady ? liveVariantsUrl(src) : null;
    if (!url || reloadedForRef.current === src) return;
    const abort = new AbortController();
    void (async () => {
      for (let asks = 0; asks < MAX_ASKS; asks++) {
        let ladder;
        let caps;
        try {
          [ladder, caps] = await Promise.all([
            api.getLiveVariants(url, { signal: abort.signal }),
            probeDecodeSupport(),
          ]);
        } catch {
          return; // The stream plays on with the ladder it has.
        }
        if (abort.signal.aborted) return;
        if (!ladder.settled) continue;
        const gained = qualitiesToLoad(
          ladder.variants,
          streamStateRef.current.masterQualities ?? [],
          ladderLimit(
            qualityChoiceRef.current,
            capabilityMaxHeightRef.current,
            caps
          )
        );
        if (gained.length > 0) {
          reloadedForRef.current = src;
          loadGrownLadder();
        }
        return;
      }
    })();
    return () => abort.abort();
  }, [
    live,
    src,
    shakaReady,
    streamStateRef,
    qualityChoiceRef,
    capabilityMaxHeightRef,
    loadGrownLadder,
  ]);
}
