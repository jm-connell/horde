import { useRef, type MutableRefObject, type SyntheticEvent } from "react";
import type { StreamType } from "../videoPlayerTypes";
import { ReloadBudget } from "./useStallRecovery";

interface Options {
  prevTimeRef: MutableRefObject<number>;
  isSeekingRef: MutableRefObject<boolean>;
  pendingSeekRef: MutableRefObject<number>;
  /** SponsorBlock check run on every timeupdate. */
  handleSkipTimeUpdate: (
    video: HTMLVideoElement,
    time: number,
    prevTime: number
  ) => void;
  streamType: StreamType;
  compatMode: boolean;
  effectiveSrc: string;
  mediaSuspended: boolean;
  chromecastCasting: boolean;
  setPlaying: (playing: boolean) => void;
  setCurrent: (sec: number) => void;
  setDuration: (sec: number) => void;
  setVideoAspect: (aspect: number) => void;
  setMediaError: (message: string | null) => void;
  /** The file whose metadata is in, or null once the element is emptied. */
  setLoadedSrc: (src: string | null) => void;
  dropTracks: () => void;
  setCaptionMode: () => void;
  hideBuffering: () => void;
  autoplay: (el: HTMLVideoElement) => void;
  scheduleBuffering: () => void;
  enterCompatMode: () => boolean;
  onProgress?: (sec: number) => void;
  /** The first frame can be shown, or the media failed (see `onReady`). */
  onReady?: () => void;
  onEnded?: () => void;
  /** It plays: from the start again, say, after its end. */
  onStarted?: () => void;
  /** Library file failed to play; resolves true when the caller recovers. */
  onSourceError?: (error: MediaError | null) => Promise<boolean | string>;
}

type VideoEvent = SyntheticEvent<HTMLVideoElement>;

/**
 * The <video> element's media event handlers: play state, the clock and
 * SponsorBlock skipping, buffering, metadata (duration, aspect, resume
 * position) and error recovery. Spread the result onto the element.
 */
export function useVideoEvents({
  prevTimeRef,
  isSeekingRef,
  pendingSeekRef,
  handleSkipTimeUpdate,
  streamType: effectiveStreamType,
  compatMode,
  effectiveSrc,
  mediaSuspended,
  chromecastCasting,
  setPlaying,
  setCurrent,
  setDuration,
  setVideoAspect,
  setMediaError,
  setLoadedSrc,
  dropTracks,
  setCaptionMode,
  hideBuffering,
  autoplay,
  scheduleBuffering,
  enterCompatMode,
  onProgress,
  onReady,
  onEnded,
  onStarted,
  onSourceError,
}: Options) {
  const fileReloadBudget = useRef(new ReloadBudget());
  return {
    onPlay: () => {
      setPlaying(true);
      setCaptionMode();
      onStarted?.();
    },
    onPause: () => setPlaying(false),
    onTimeUpdate: (e: VideoEvent) => {
      const t = e.currentTarget.currentTime;
      const prev = prevTimeRef.current;
      prevTimeRef.current = t;
      setCurrent(t);
      // Emptied for another file, the element reports 0: not a place anyone
      // watched to.
      if (e.currentTarget.readyState > 0) onProgress?.(t);
      if (t > prev + 0.02 && !e.currentTarget.paused) {
        hideBuffering();
      }
      handleSkipTimeUpdate(e.currentTarget, t, prev);
    },
    onSeeked: () => {
      isSeekingRef.current = false;
      hideBuffering();
    },
    onSeeking: () => {
      isSeekingRef.current = true;
    },
    onWaiting: scheduleBuffering,
    onPlaying: () => {
      hideBuffering();
      onReady?.();
    },
    onCanPlay: () => {
      hideBuffering();
      onReady?.();
    },
    onEmptied: () => setLoadedSrc(null),
    onLoadedMetadata: (e: VideoEvent) => {
      const el = e.currentTarget;
      setLoadedSrc(effectiveSrc);
      setDuration(el.duration);
      if (el.videoWidth > 0 && el.videoHeight > 0) {
        setVideoAspect(el.videoWidth / el.videoHeight);
      }
      const seekTarget = pendingSeekRef.current;
      if (seekTarget > 1 && seekTarget < el.duration) {
        el.currentTime = seekTarget;
      }
      pendingSeekRef.current = 0;
      if (!chromecastCasting && !mediaSuspended) autoplay(el);
    },
    onEnded,
    onError: (e: VideoEvent) => {
      hideBuffering();
      onReady?.();
      if (effectiveStreamType === "dash") {
        if (enterCompatMode()) return;
        setMediaError(
          "The preview stream failed. Check your connection and try again."
        );
        return;
      }
      if (compatMode) {
        setMediaError(
          "Compatibility-mode preview failed. Try again or download the video."
        );
        return;
      }
      if (!effectiveSrc) return;
      const el = e.currentTarget;
      // A file that was already playing can be decoded: an error now is a
      // hiccup (a phone took the decoder away, a read failed), so load it
      // again at the playhead. Only repeated failures at one spot go on.
      const at = Math.max(el.currentTime, prevTimeRef.current);
      if (at > 1 && fileReloadBudget.current.take(at)) {
        pendingSeekRef.current = at;
        dropTracks();
        el.load();
        return;
      }
      const failedSrc = el.currentSrc;
      const fail = () =>
        setMediaError(
          "This video could not be played. Check your connection and try again."
        );
      if (!onSourceError) {
        fail();
        return;
      }
      void onSourceError(el.error).then((handled) => {
        // Ignore the answer if the player moved on to another file meanwhile.
        if (el.currentSrc !== failedSrc) return;
        if (typeof handled === "string") setMediaError(handled);
        else if (!handled) fail();
      });
    },
  };
}
