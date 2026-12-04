import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type MutableRefObject,
  type RefObject,
  type SetStateAction,
} from "react";
import type { ShakaPlayer } from "shaka-player/dist/shaka-player.dash.js";
import { usePlaybackHealth } from "../../hooks/usePlaybackHealth";
import {
  freshStreamState,
  selectQualityTrack,
  stateAfterDowngrade,
  downgradeNeedsReload,
  stateAfterPick,
  useApplyShakaQuality,
  type StreamQualityState,
} from "../../hooks/useShakaDash";
import type { StreamQuality } from "../../hooks/useSettings";
import { trackQuality } from "../../utils/decodeCapability";
import {
  abrRestrictions,
  streamQualityToChoice,
  type QualityChoice,
} from "../videoPlayerQuality";
import type { StreamType } from "../videoPlayerTypes";
import { useLiveLadder } from "./useLiveLadder";
import { liveResumeTime } from "./useLiveResume";

/** A viewer this close to the newest segment counts as watching live. */
const LIVE_EDGE_SEC = 45;

interface Options {
  videoRef: RefObject<HTMLVideoElement | null>;
  shakaPlayerRef: MutableRefObject<ShakaPlayer | null>;
  src: string;
  streamType: StreamType;
  /** A live broadcast: its ladder can grow after it starts (`useLiveLadder`). */
  live: boolean;
  compatMode: boolean;
  shakaReady: boolean;
  dashReloadToken: number;
  setDashReloadToken: Dispatch<SetStateAction<number>>;
  /** Where to resume after a reload that the downgrade triggers. */
  pendingSeekRef: MutableRefObject<number>;
  defaultStreamQuality: StreamQuality;
  /** Tell the viewer why the quality changed. */
  showQualityNotice: (msg: string) => void;
}

/**
 * Stream quality for the quality menu and the page chrome: the viewer's pick,
 * the ladder Shaka offers, the quality actually playing, and the automatic
 * downgrade when playback health says the device can't keep up.
 */
export function useStreamQuality({
  videoRef,
  shakaPlayerRef,
  src,
  streamType: effectiveStreamType,
  live,
  compatMode,
  shakaReady,
  dashReloadToken,
  setDashReloadToken,
  pendingSeekRef,
  defaultStreamQuality,
  showQualityNotice,
}: Options) {
  const capabilityMaxHeightRef = useRef<number>(2160);
  /** This stream's quality state; a reload of the stream keeps it. */
  const streamStateRef = useRef<StreamQualityState>(freshStreamState());
  const [qualityChoice, setQualityChoice] = useState<QualityChoice>(() =>
    streamQualityToChoice(defaultStreamQuality)
  );
  /** Distinct short-side qualities (min(w,h)), not raw frame heights. */
  const [availableHeights, setAvailableHeights] = useState<number[]>([]);
  /** Live ABR / selected track quality (YouTube ladder), when known. */
  const [activeQuality, setActiveQuality] = useState<number | null>(null);
  const qualityChoiceRef = useRef(qualityChoice);
  qualityChoiceRef.current = qualityChoice;
  /**
   * What the viewer asked for (the setting, or a pick from the menu). A load
   * relabels the choice to the best quality its ladder has; a live stream's
   * ladder can grow afterwards, and then this is the choice again.
   */
  const wantedChoiceRef = useRef(qualityChoice);
  const variantTracksRef = useRef<
    {
      width?: number | null;
      height?: number | null;
      bandwidth?: number;
    }[]
  >([]);
  /** A new source starts from the setting again with an empty ladder. */
  const resetQuality = useCallback(() => {
    streamStateRef.current = freshStreamState();
    setAvailableHeights([]);
    setActiveQuality(null);
    wantedChoiceRef.current = streamQualityToChoice(defaultStreamQuality);
    setQualityChoice(wantedChoiceRef.current);
  }, [defaultStreamQuality]);

  // Keep the quality chip honest: Auto often sits well below the ladder ceiling.
  useEffect(() => {
    if (effectiveStreamType !== "dash" || !shakaReady) {
      setActiveQuality(null);
      return;
    }
    const p = shakaPlayerRef.current;
    if (!p) return;

    const sync = () => {
      try {
        const tracks = p.getVariantTracks() ?? [];
        variantTracksRef.current = tracks;
        const active = tracks.find((t) => t.active);
        const q = active ? trackQuality(active) : null;
        setActiveQuality(q);
      } catch {
        // player may be mid-destroy
      }
    };
    sync();
    p.addEventListener("adaptation", sync);
    p.addEventListener("variantchanged", sync);
    const id = window.setInterval(sync, 2500);
    return () => {
      p.removeEventListener("adaptation", sync);
      p.removeEventListener("variantchanged", sync);
      window.clearInterval(id);
    };
  }, [effectiveStreamType, shakaReady, dashReloadToken, src, shakaPlayerRef]);

  // Progressive / compat: report video element's decoded size when known.
  useEffect(() => {
    if (effectiveStreamType === "dash" && !compatMode) return;
    const el = videoRef.current;
    if (!el) return;
    const sync = () => {
      const q = trackQuality({
        width: el.videoWidth || null,
        height: el.videoHeight || null,
      });
      const next = q > 0 ? q : null;
      setActiveQuality(next);
    };
    sync();
    el.addEventListener("loadedmetadata", sync);
    el.addEventListener("resize", sync);
    return () => {
      el.removeEventListener("loadedmetadata", sync);
      el.removeEventListener("resize", sync);
    };
  }, [effectiveStreamType, compatMode, src, videoRef]);

  const applyQualityChoice = useApplyShakaQuality(
    shakaPlayerRef,
    capabilityMaxHeightRef,
    variantTracksRef,
    setQualityChoice
  );

  /** Load this stream again where it is playing (a codec changes on a load). */
  const reloadHere = useCallback(() => {
    const t = videoRef.current?.currentTime ?? 0;
    if (t > 1) pendingSeekRef.current = t;
    setDashReloadToken((n) => n + 1);
  }, [videoRef, pendingSeekRef, setDashReloadToken]);

  /** Where the viewer was when the grown ladder was loaded (see below). */
  const ladderLeftRef = useRef<{ behind: number; paused: boolean } | null>(
    null
  );
  /**
   * The live ladder gained qualities: load it, at the quality asked for. A
   * live load starts at the live edge and playing, so where the viewer was
   * (behind live, paused) is put back once it is ready.
   */
  const loadGrownLadder = useCallback(() => {
    const video = videoRef.current;
    const p = shakaPlayerRef.current;
    if (video && p) {
      try {
        ladderLeftRef.current = {
          behind: Math.max(0, p.seekRange().end - video.currentTime),
          paused: video.paused,
        };
      } catch {
        ladderLeftRef.current = null; // The player may be mid-destroy.
      }
    }
    const wanted = wantedChoiceRef.current;
    const now = qualityChoiceRef.current;
    if (
      typeof wanted === "number" &&
      typeof now === "number" &&
      wanted > now &&
      !streamStateRef.current.downgrade
    ) {
      setQualityChoice(wanted);
    }
    reloadHere();
  }, [reloadHere, videoRef, shakaPlayerRef]);
  useEffect(() => {
    const left = ladderLeftRef.current;
    const video = videoRef.current;
    const p = shakaPlayerRef.current;
    if (!shakaReady || !left || !video || !p) return;
    ladderLeftRef.current = null;
    const restore = () => {
      try {
        // At the live edge a load lands there by itself.
        if (left.behind > LIVE_EDGE_SEC) {
          video.currentTime = liveResumeTime(p.seekRange(), left.behind);
        }
      } catch (err) {
        console.warn(
          "[live] could not return to where the stream was left",
          err
        );
      }
      if (left.paused) video.pause();
    };
    // Not before the new load can play: Shaka moves the playhead to the live
    // edge once it has the metadata, and the page starts it playing then.
    if (video.readyState >= 3) {
      restore();
      return;
    }
    video.addEventListener("canplay", restore, { once: true });
    return () => video.removeEventListener("canplay", restore);
  }, [shakaReady, videoRef, shakaPlayerRef]);
  useLiveLadder({
    live,
    src,
    shakaReady,
    streamStateRef,
    qualityChoiceRef,
    capabilityMaxHeightRef,
    loadGrownLadder,
  });

  const pickQuality = useCallback(
    (choice: QualityChoice) => {
      wantedChoiceRef.current = choice;
      const stream = streamStateRef.current;
      const next = stateAfterPick(stream, choice);
      if (next) {
        // Another codec's ladder has it (or Auto leaves that ladder): load
        // this video again with the codecs the state now names.
        streamStateRef.current = next;
        setQualityChoice(choice);
        reloadHere();
        return;
      }
      // Explicit ladder picks override the step-down.
      if (choice !== "auto") {
        stream.downgrade = null;
        capabilityMaxHeightRef.current = Math.max(
          capabilityMaxHeightRef.current,
          typeof choice === "number" ? choice : 2160
        );
      }
      applyQualityChoice(choice);
    },
    [applyQualityChoice, reloadHere]
  );

  usePlaybackHealth({
    enabled: effectiveStreamType === "dash" && shakaReady,
    player: shakaReady ? shakaPlayerRef.current : null,
    onDowngrade: ({ maxHeight, skipCodec, notice }) => {
      const p = shakaPlayerRef.current;
      if (!p) return;
      const reload = downgradeNeedsReload(streamStateRef.current, skipCodec);
      streamStateRef.current = stateAfterDowngrade(
        streamStateRef.current,
        maxHeight,
        skipCodec
      );
      capabilityMaxHeightRef.current = Math.min(
        capabilityMaxHeightRef.current,
        maxHeight
      );
      // Relabel the menu to the new ceiling so UI matches what can play.
      setQualityChoice(maxHeight);
      try {
        if (reload) {
          // Codec family change needs a reload so Shaka re-filters AdaptationSets.
          // The reload reads streamStateRef.
          reloadHere();
        } else {
          const tracks = p.getVariantTracks() ?? [];
          variantTracksRef.current = tracks;
          p.configure({
            abr: { enabled: false },
            restrictions: abrRestrictions(maxHeight, tracks),
          });
          const candidates = tracks.filter((t) => trackQuality(t) <= maxHeight);
          candidates.sort((a, b) => {
            const qa = trackQuality(a);
            const qb = trackQuality(b);
            if (qb !== qa) return qb - qa;
            return (b.bandwidth ?? 0) - (a.bandwidth ?? 0);
          });
          if (candidates[0]) {
            selectQualityTrack(p, candidates[0]);
          }
        }
      } catch (err) {
        console.warn("[preview-health] configure failed", err);
      }
      showQualityNotice(notice);
    },
  });

  return {
    qualityChoice,
    setQualityChoice,
    qualityChoiceRef,
    availableHeights,
    setAvailableHeights,
    activeQuality,
    capabilityMaxHeightRef,
    streamStateRef,
    variantTracksRef,
    pickQuality,
    resetQuality,
  };
}
