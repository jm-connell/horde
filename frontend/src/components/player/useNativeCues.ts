import { useEffect, type RefObject } from "react";
import { nativeCues, parseVttLines } from "../../utils/vtt";

/** Take the cues of a track's list that are not ours out of it. */
function dropOthers(list: TextTrackCueList | null, ours: Set<TextTrackCue>) {
  for (const cue of Array.from(list ?? [])) {
    if (!ours.has(cue)) cue.track?.removeCue(cue);
  }
}

/**
 * While the browser paints the captions itself (`src` set: picture in picture,
 * the iPhone's fullscreen), its showing track gets the overlay's lines, a word
 * at a time (see `nativeCues`), in place of the file's own cues.
 */
export function useNativeCues(
  videoRef: RefObject<HTMLVideoElement | null>,
  src: string | null
) {
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !src) return;
    const controller = new AbortController();
    const { signal } = controller;
    let ours = new Set<TextTrackCue>();
    const fill = () => {
      const showing = Array.from(v.textTracks).find(
        (t) => t.mode === "showing"
      );
      if (!showing) return;
      dropOthers(showing.cues, ours);
      for (const cue of ours) {
        if (cue.track === showing) continue;
        cue.track?.removeCue(cue);
        showing.addCue(cue);
      }
    };

    fetch(src, { signal })
      .then((r) => {
        if (!r.ok) throw new Error(`subtitle fetch ${r.status}`);
        return r.text();
      })
      .then((text) => {
        if (signal.aborted) return;
        ours = new Set(
          nativeCues(parseVttLines(text)).map((c) => {
            const cue = new VTTCue(c.startSec, c.endSec, c.text);
            cue.align = "center";
            return cue;
          })
        );
        fill();
        // Shaka shows its track a moment later, and a <track> that loads its
        // file drops the cues it had (its events do not bubble).
        v.textTracks.addEventListener("change", fill, { signal });
        v.addEventListener("load", fill, { signal, capture: true });
        v.addEventListener("error", fill, { signal, capture: true });
      })
      .catch(() => {
        // The track keeps the file's own cues.
      });
    return () => {
      controller.abort();
      for (const cue of ours) cue.track?.removeCue(cue);
    };
  }, [videoRef, src]);
}
