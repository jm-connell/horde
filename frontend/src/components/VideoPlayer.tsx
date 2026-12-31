import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import PlayerOverlays from "./PlayerOverlays";
import { SPEED_STEPS, snapRateToStep } from "./player/constants";
import { useChapters } from "./player/useChapters";
import SkipNoticeChip from "./player/SkipNotice";
import { useSkipSegments } from "./player/useSkipSegments";
import MiniPlayerFrame from "./player/MiniPlayerFrame";
import { useMiniPlayer } from "./player/useMiniPlayer";
import ControlBar from "./player/ControlBar";
import { useFrameInset } from "./player/useFrameInset";
import {
  PLAYER_ASIDE_QUERY,
  besidePictureOnDesktop,
} from "./player/playerAside";
import { playerLayout } from "./player/playerLayout";
import { usePlayerViewMode } from "./player/usePlayerViewMode";
import { useTrackGate } from "./player/useTrackGate";
import { useVideoEvents } from "./player/useVideoEvents";
import { usePlayerVolume } from "./player/usePlayerVolume";
import { usePlayerSource } from "./player/usePlayerSource";
import { useStreamQuality } from "./player/useStreamQuality";
import { useControlsVisibility } from "./player/useControlsVisibility";
import { useHoldToSpeed } from "./player/useHoldToSpeed";
import { useFullscreen } from "./player/useFullscreen";
import { usePictureInPicture } from "./player/usePictureInPicture";
import { usePlayerBodyFlags } from "./player/usePlayerBodyFlags";
import { useCaptions } from "./player/useCaptions";
import { useCasting } from "./player/useCasting";
import { usePlayerMenu } from "./player/usePlayerMenu";
import { usePlayerKeyboard } from "./player/usePlayerKeyboard";
import SubtitleOverlay from "./SubtitleOverlay";
import { useSettings } from "../hooks/useSettings";
import { useShownText } from "../hooks/useShownText";
import type { Chapter } from "../utils";
import { useIsMobile, useTouchPhone } from "../hooks/useIsMobile";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useShakaDashLoad } from "../hooks/useShakaDash";
import { clipBarRange, clipMarkAtBar } from "./player/clipMarkers";
import { useLiveResume } from "./player/useLiveResume";
import { ReloadBudget, useStallRecovery } from "./player/useStallRecovery";
import { behindLive, useLiveWindow } from "./player/useLiveWindow";
import type { ShakaPlayer } from "shaka-player/dist/shaka-player.dash.js";

import type { VideoPlayerProps } from "./videoPlayerTypes";
import { resolveHotkeys } from "../hotkeys";
import AudioCover from "./player/AudioCover";
import UpNextOverlay from "./player/UpNextOverlay";
import { ArrowIcon, PauseIcon, PlayIcon } from "./icons";

export type { StreamType, SubtitleSource, ViewMode } from "./videoPlayerTypes";

const DEFAULT_HOTKEYS = resolveHotkeys({});
const noTheater = () => undefined;

const NO_CHAPTERS: Chapter[] = [];

export default function VideoPlayer({
  src,
  streamType: streamTypeProp = "file",
  live = false,
  progressiveFallbackSrc: progressiveFallbackProp,
  videoId,
  hasCompat,
  storyboard = null,
  mimeType = "video/mp4",
  poster = null,
  audioOnly = false,
  aspect = null,
  mode,
  onModeChange,
  tracks = [],
  onEnded,
  variant = "full",
  title,
  onExpand,
  onClose,
  subtitleSize = "medium",
  subtitleLeft = 20,
  subtitleOffset = 12,
  onSubtitlePositionChange,
  defaultRate = 1,
  volume: volumeProp,
  onVolumeChange,
  initialPosition = 0,
  onProgress,
  onReady,
  onLiveBehind,
  clipMarkers = null,
  chapters: allChapters = NO_CHAPTERS,
  sponsorSegments = [],
  sponsorShowNotice = true,
  sponsorSkipMode = "auto",
  subtitlesPending = false,
  onSubtitlesRefresh,
  miniWidth = null,
  onMiniResize,
  onMiniMove,
  onMiniMoveEnd,
  upNext = null,
  onCancelUpNext,
  onPlayUpNext,
  autoplayRelated = true,
  singleKeyShortcuts = true,
  hotkeys = DEFAULT_HOTKEYS,
  onAutoplayRelatedChange,
  onFrameInsetChange,
  onAside,
  asideOpener = null,
  mediaSuspended = false,
  blockingOverlay,
  onSourceError,
}: VideoPlayerProps) {
  const isMini = variant === "mini";
  const streamType = live ? "dash" : streamTypeProp;
  const progressiveFallbackSrc = live ? undefined : progressiveFallbackProp;
  const isMobile = useIsMobile();
  const touchPhone = useTouchPhone();
  const [settings] = useSettings();
  const videoRef = useRef<HTMLVideoElement>(null);
  const shakaPlayerRef = useRef<ShakaPlayer | null>(null);
  const playerRootRef = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState(false);
  const [current, setCurrent] = useState(0);
  const [duration, setDuration] = useState(0);
  const { volume, muted, applyVolume, toggleMute } = usePlayerVolume(
    videoRef,
    src,
    volumeProp ?? 1,
    onVolumeChange
  );
  const [captionLang, setCaptionLang] = useState<string | null>(null);
  const { loadedSrc, setLoadedSrc, dropTracks } = useTrackGate();
  const {
    available: castAvailable,
    casting,
    chromecastCasting,
    deviceName: castDeviceName,
    onCastClick,
    toggleChromecastPlay,
    seekChromecast,
  } = useCasting({
    videoRef,
    videoId,
    hasCompat,
    src,
    mimeType,
    title,
    poster,
    tracks,
    captionLang,
    dropTracks,
    onProgress,
    setCurrent,
    setDuration,
    setPlaying,
  });
  const [rate, setRate] = useState(() => snapRateToStep(defaultRate));
  const { openMenu, menuOpen, toggleMenu, closeMenu, closeMenus } =
    usePlayerMenu();
  const {
    isNativeFullscreen,
    toggleNativeFullscreen,
    userInitiatedFullscreen,
  } = useFullscreen(playerRootRef, videoRef);
  const { requestPiP } = usePictureInPicture(videoRef, touchPhone);
  usePlayerBodyFlags(playing, isMini, mode);
  // The file's own shape once it is read; until then the one it should have,
  // never the shape of the file that played before it.
  const [measured, setMeasured] = useState<{
    src: string;
    aspect: number;
  } | null>(null);
  const videoAspect = measured?.src === src ? measured.aspect : aspect;

  useFrameInset(onFrameInsetChange, videoRef, {
    isMini,
    isNativeFullscreen,
    mode,
    videoAspect,
  });
  const suppressClick = useRef(false);
  const {
    miniControlsVisible,
    revealMiniControls,
    onMiniResizePointerDown,
    onMiniMovePointerDown,
  } = useMiniPlayer({
    isMini,
    playing,
    isMobile,
    playerRootRef,
    suppressClick,
    miniWidth,
    onMiniResize,
    onMiniMove,
    onMiniMoveEnd,
  });

  const prevTimeRef = useRef(0);
  const isSeekingRef = useRef(false);
  const skip = useSkipSegments({
    videoRef,
    prevTimeRef,
    isSeekingRef,
    sponsorSegments,
    sponsorSkipMode,
    sponsorShowNotice,
  });
  const { noteSeek } = skip;
  const shown = useShownText();
  const chapters = useMemo(
    () => allChapters.map((c) => ({ ...c, title: shown(c.title) })),
    [allChapters, shown]
  );
  const { hoveredChapter, setHoveredChapterSec, nextChapterStart } =
    useChapters(chapters);
  const scrubberRef = useRef<HTMLDivElement>(null);

  const {
    effectiveStreamType,
    effectiveSrc,
    compatMode,
    shakaReady,
    setShakaReady,
    dashReloadToken,
    setDashReloadToken,
    pendingSeekRef,
    buffering,
    setBuffering,
    hideBuffering,
    scheduleBuffering,
    autoplay,
    mediaError,
    setMediaError,
    qualityNotice,
    showQualityNotice,
    enterCompatMode,
    retryPlayback,
    resetSource,
  } = usePlayerSource({
    videoRef,
    shakaPlayerRef,
    isSeekingRef,
    src,
    streamType,
    progressiveFallbackSrc,
    initialPosition,
    mediaSuspended,
    casting: chromecastCasting,
    dropTracks,
  });
  const tracksMounted =
    effectiveStreamType !== "dash" && loadedSrc === effectiveSrc;

  const {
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
  } = useStreamQuality({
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
    defaultStreamQuality: settings.defaultStreamQuality,
    showQualityNotice,
  });

  useEffect(() => {
    skip.reset();
    prevTimeRef.current = 0;
    clearCcNotice();
    resetSource();
    resetQuality();
    closeMenu("quality");
    // Seed from the setting once per src; in-player changes stay session-scoped.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- seed once per src; later setting changes must not reset the in-player choice
  }, [src]);

  useEffect(() => {
    if (!mediaSuspended) return;
    setBuffering(true);
    setPlaying(false);
    videoRef.current?.pause();
  }, [mediaSuspended, setBuffering]);

  // Set below, once the reload function exists (it needs this hook's refs).
  const reloadStreamRef = useRef<() => boolean>(() => false);
  useShakaDashLoad({
    src,
    effectiveStreamType,
    dashReloadToken,
    mediaSuspended,
    live,
    videoRef,
    startTimeRef: pendingSeekRef,
    shakaPlayerRef,
    qualityChoiceRef,
    capabilityMaxHeightRef,
    streamStateRef,
    variantTracksRef,
    casting: chromecastCasting,
    enterCompatMode,
    reloadStream: () => reloadStreamRef.current(),
    setShakaReady,
    setAvailableHeights,
    setQualityChoice,
    setMediaError,
    setBuffering,
  });

  const {
    nativeTextActive,
    ccNotice,
    clearCcNotice,
    cycleCaptions,
    setCaptionMode,
    activeSubtitleSrc,
  } = useCaptions({
    videoRef,
    shakaPlayerRef,
    src,
    tracks,
    streamType: effectiveStreamType,
    shakaReady,
    tracksMounted,
    playing,
    mode,
    userInitiatedFullscreen,
    captionLang,
    setCaptionLang,
    subtitlesPending,
    onSubtitlesRefresh,
  });

  const liveWindow = useLiveWindow(shakaPlayerRef, live, shakaReady);
  /** Load the same stream again (a live reconnect, a stalled stream). */
  const reconnectLive = useCallback(() => {
    setMediaError(null);
    setBuffering(true);
    setDashReloadToken((n) => n + 1);
  }, [setMediaError, setBuffering, setDashReloadToken]);
  /**
   * Load the stream again at the playhead, as a page refresh would: what gets
   * a stream going again after it froze or its media requests failed. False
   * once several reloads in a row did not help.
   */
  const reloadBudgetRef = useRef(new ReloadBudget());
  const reloadStream = useCallback(() => {
    const time = videoRef.current?.currentTime ?? 0;
    const budget = reloadBudgetRef.current;
    if (!budget.take(time)) return false;
    pendingSeekRef.current = budget.position;
    reconnectLive();
    return true;
  }, [pendingSeekRef, reconnectLive]);
  reloadStreamRef.current = reloadStream;
  useLiveResume({
    enabled: live,
    videoRef,
    shakaPlayerRef,
    shakaReady,
    reconnect: reconnectLive,
  });
  useStallRecovery({
    enabled:
      effectiveStreamType === "dash" &&
      !live &&
      shakaReady &&
      !mediaSuspended &&
      !chromecastCasting &&
      !mediaError,
    videoRef,
    shakaPlayerRef,
    reload: reloadStream,
    fallback: enterCompatMode,
    setMediaError,
  });

  const seekTo = useCallback(
    (sec: number) => {
      const t = Math.max(0, sec);
      const from = Math.max(
        videoRef.current?.currentTime ?? 0,
        prevTimeRef.current
      );
      noteSeek(from, t);
      isSeekingRef.current = true;
      prevTimeRef.current = t;
      setCurrent(t);
      if (chromecastCasting) {
        seekChromecast(t);
        return;
      }
      if (videoRef.current) videoRef.current.currentTime = t;
    },
    [chromecastCasting, seekChromecast, noteSeek]
  );

  // A timestamp was clicked (a chapter, a comment, the description, an Ask
  // answer): go there and play, also when the video was paused.
  useEffect(() => {
    const handler = (e: Event) => {
      const { sec } = (e as CustomEvent<{ sec: number }>).detail;
      seekTo(sec);
      if (chromecastCasting || mediaSuspended) return;
      videoRef.current?.play().catch(() => undefined);
    };
    window.addEventListener("horde:seek", handler);
    return () => window.removeEventListener("horde:seek", handler);
  }, [seekTo, chromecastCasting, mediaSuspended]);

  useEffect(() => {
    if (videoRef.current) videoRef.current.playbackRate = rate;
  }, [rate, src]);

  useEffect(() => {
    const el = videoRef.current;
    if (!el || chromecastCasting || mediaSuspended) return;
    if (src) {
      autoplay(el);
      return;
    }
    // Nothing to play yet. Without its `src` an element keeps what it has
    // loaded: let go of it, or it plays on under the next video's title.
    el.removeAttribute("src");
    el.load();
  }, [src, chromecastCasting, mediaSuspended, autoplay]);

  const togglePlay = useCallback(() => {
    if (suppressClick.current) return;
    if (chromecastCasting) {
      toggleChromecastPlay();
      return;
    }
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play();
    else v.pause();
  }, [chromecastCasting, toggleChromecastPlay]);

  const { toggleTheater, toggleWindowed, exitWindowed } = usePlayerViewMode(
    mode,
    onModeChange
  );

  const stepRate = useCallback((dir: 1 | -1) => {
    setRate((r) => {
      const idx = SPEED_STEPS.indexOf(r);
      const base = idx === -1 ? SPEED_STEPS.indexOf(1) : idx;
      const next = Math.min(SPEED_STEPS.length - 1, Math.max(0, base + dir));
      return SPEED_STEPS[next];
    });
  }, []);

  const {
    controlsVisible,
    revealControls,
    hideControls,
    onPlayerMouseMove,
    onPlayerMouseLeave,
    onControlsInteractionStart,
    onControlsInteractionEnd,
  } = useControlsVisibility({
    isMini,
    playing,
    menuOpen,
    revealMiniControls,
  });

  usePlayerKeyboard({
    videoRef,
    mode,
    isMini,
    singleKeyShortcuts,
    hotkeys,
    volume,
    hasChapters: chapters.length > 0,
    togglePlay,
    // The small layout gives the player the full width: no theater there.
    toggleTheater: isMobile ? noTheater : toggleTheater,
    toggleWindowed,
    exitWindowed,
    cancelUpNext: upNext ? onCancelUpNext : undefined,
    cycleCaptions,
    seekTo,
    nextChapterStart,
    applyVolume,
    stepRate,
    revealControls,
  });

  // Phones, YouTube-style: a tap on the picture shows or hides the controls;
  // the large centre button plays and pauses.
  const touchControls = touchPhone && !isMini;
  const onMobileTap = useCallback(() => {
    if (menuOpen) closeMenus();
    else if (controlsVisible) hideControls();
    else revealControls();
  }, [menuOpen, closeMenus, controlsVisible, hideControls, revealControls]);

  const {
    endHold,
    onVideoPointerDown,
    onVideoPointerUp,
    onVideoPointerCancel,
    onVideoClick,
  } = useHoldToSpeed({
    videoRef,
    isMini,
    isMobile: touchPhone,
    rate,
    setRate,
    holdPlaybackRate: settings.holdPlaybackRate,
    suppressClick,
    togglePlay: menuOpen ? closeMenus : togglePlay,
    onMobileTap,
  });

  const videoEvents = useVideoEvents({
    prevTimeRef,
    isSeekingRef,
    pendingSeekRef,
    handleSkipTimeUpdate: skip.handleTimeUpdate,
    streamType: effectiveStreamType,
    compatMode,
    effectiveSrc,
    mediaSuspended,
    chromecastCasting,
    setPlaying,
    setCurrent,
    setDuration,
    setVideoAspect: (value) => setMeasured({ src, aspect: value }),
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
    // Whoever plays it again does not want the next one.
    onStarted: onCancelUpNext,
    onSourceError,
  });
  // A failure that never reaches the media element (Shaka's own) ends the
  // wait for a first frame too.
  const onReadyRef = useRef(onReady);
  onReadyRef.current = onReady;
  useEffect(() => {
    if (mediaError) onReadyRef.current?.();
  }, [mediaError]);

  // Room beside the picture for the page to fill (a stream's live chat): in
  // theater and fit window on a wide window, and in element fullscreen on a
  // touch screen. Desktop fullscreen stays video only.
  const coarsePointer = useMediaQuery("(pointer: coarse)");
  const asideWide = useMediaQuery(PLAYER_ASIDE_QUERY);
  const asideRef = useRef<HTMLDivElement>(null);
  const showAside =
    !isMini &&
    (isNativeFullscreen
      ? coarsePointer
      : besidePictureOnDesktop(mode, asideWide));
  useEffect(() => {
    if (!onAside) return;
    onAside(showAside ? asideRef.current : null);
    return () => onAside(null);
  }, [showAside, onAside]);
  const asideOpenerRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const pending = asideOpener?.focus;
    if (!pending?.current) return;
    pending.current = false;
    asideOpenerRef.current?.focus({ preventScroll: true });
  }, [asideOpener]);

  const {
    wrapperClass,
    innerClass,
    miniStyle,
    videoClass,
    videoStyle,
    subtitleClass,
  } = playerLayout({
    isMini,
    isMobile,
    isNativeFullscreen,
    mode,
    videoAspect,
    canMoveMini: Boolean(onMiniMove),
    subtitleSize,
  });

  // Live: the seek bar spans the DVR window, 0 = its oldest segment.
  const liveStart = liveWindow?.start ?? 0;
  const barCurrent = liveWindow
    ? Math.min(Math.max(0, current - liveStart), liveWindow.end - liveStart)
    : current;
  const barDuration = liveWindow ? liveWindow.end - liveStart : duration;
  const barSeekTo = useCallback(
    (sec: number) => seekTo(liveStart + sec),
    [seekTo, liveStart]
  );
  const goLive = useCallback(() => {
    const p = shakaPlayerRef.current;
    if (p) p.goToLive();
    else if (liveWindow) seekTo(liveWindow.end);
    videoRef.current?.play().catch(() => undefined);
  }, [liveWindow, seekTo]);
  const liveBehind = liveWindow ? behindLive(liveWindow, current) : null;
  useEffect(() => {
    if (liveBehind != null) onLiveBehind?.(liveBehind);
  }, [liveBehind, onLiveBehind]);
  const clipRange = clipMarkers
    ? clipBarRange(clipMarkers, liveWindow, Date.now())
    : null;
  const onClipMove = clipMarkers?.onMove
    ? (which: "start" | "end", barSec: number) => {
        const mark = clipMarkAtBar(barSec, live, liveWindow, Date.now());
        if (mark) clipMarkers.onMove?.(which, mark);
      }
    : undefined;
  const liveControl = live
    ? {
        behindSec: liveBehind ?? 0,
        isLive: liveWindow?.isLive ?? true,
        onGoLive: goLive,
      }
    : null;

  // Ultrawide (e.g. 2:1) letterboxes inside a 16:9 dock — compact the up-next
  // card so it stays within the visible video picture.
  const compactUpNext = videoAspect != null && videoAspect >= 2.0;

  return (
    <div
      ref={playerRootRef}
      // A row while the aside is offered (theater's wrapper is a block).
      className={`${wrapperClass}${showAside ? " flex" : ""}`}
      style={miniStyle}
      onPointerDown={isMini && onMiniMove ? onMiniMovePointerDown : undefined}
    >
      <div
        className={`${innerClass}${showAside ? " min-w-0" : ""}${
          !isMini && playing && !controlsVisible ? " cursor-none" : ""
        }`}
        // Dragging the mini player with a finger is not scrolling the page.
        style={{ touchAction: isMini && onMiniMove ? "none" : "manipulation" }}
        // After a tap, browsers send a mouse move that never happened, which
        // brought back the controls that the tap had just hidden. A pointer
        // event says what moved.
        onMouseMove={touchControls ? undefined : onPlayerMouseMove}
        onPointerMove={
          touchControls
            ? (e) => {
                if (e.pointerType === "mouse") onPlayerMouseMove();
              }
            : undefined
        }
        // Also for the mouse alone: after a tap the browser moves its mouse back
        // to where a real one rests, which is no reason to hide the controls.
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") onPlayerMouseLeave();
        }}
        // Tab reaches the controls while they are hidden: show where it is.
        onFocus={(e) => {
          if (e.target.matches(":focus-visible")) onPlayerMouseMove();
        }}
        onTouchStart={
          isMini
            ? revealMiniControls
            : (e) => {
                // A tap on the picture is handled by onMobileTap on release.
                if (touchControls && e.target === videoRef.current) return;
                revealControls();
              }
        }
      >
        {/* eslint-disable-next-line jsx-a11y/media-has-caption -- subtitle <track>s are rendered per available language below; the rule only recognises a static kind="captions" */}
        <video
          key={effectiveStreamType === "dash" ? "dash" : "file"}
          ref={videoRef}
          src={
            effectiveStreamType === "dash"
              ? undefined
              : effectiveSrc || undefined
          }
          playsInline
          {...{ "x-webkit-airplay": "allow" }}
          controls={false}
          onClick={onVideoClick}
          {...videoEvents}
          onPointerDown={isMini ? undefined : onVideoPointerDown}
          onPointerUp={isMini ? undefined : onVideoPointerUp}
          onPointerCancel={isMini ? undefined : onVideoPointerCancel}
          onMouseLeave={isMini ? undefined : endHold}
          className={`${videoClass} ${subtitleClass}`}
          style={videoStyle}
        >
          {/* Kept for PiP / iOS native-fullscreen fallback; overlay paints normally. */}
          {tracksMounted &&
            tracks.map((t) => (
              <track
                key={`${effectiveSrc}-${t.lang}`}
                kind="subtitles"
                src={t.src}
                srcLang={t.lang}
                label={t.lang}
              />
            ))}
        </video>

        {audioOnly && <AudioCover poster={poster} isMini={isMini} />}

        {activeSubtitleSrc && !nativeTextActive && !chromecastCasting && (
          <SubtitleOverlay
            videoRef={videoRef}
            src={activeSubtitleSrc}
            size={subtitleSize}
            left={subtitleLeft}
            offset={subtitleOffset}
            centered={isMobile && !isMini}
            active
            onPositionChange={
              isMobile && !isMini ? undefined : onSubtitlePositionChange
            }
            timelineRef={isMini ? undefined : scrubberRef}
            controlsVisible={!isMini && controlsVisible}
          />
        )}

        {blockingOverlay}

        <PlayerOverlays
          buffering={buffering && !blockingOverlay}
          mediaError={mediaError}
          casting={chromecastCasting}
          castDeviceName={castDeviceName}
          qualityNotice={qualityNotice}
          compatMode={compatMode}
          isMini={isMini}
          isPreview={streamType === "dash"}
          onRetry={retryPlayback}
        />

        {touchControls && !blockingOverlay && !buffering && !mediaError && (
          <button
            type="button"
            onClick={() => {
              togglePlay();
              revealControls();
            }}
            aria-label={playing ? "Pause video" : "Play video"}
            className={`absolute left-1/2 top-1/2 z-6 flex h-16 w-16 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-black/55 text-2xl leading-none text-white transition-opacity duration-300 ${
              controlsVisible ? "opacity-100" : "pointer-events-none opacity-0"
            }`}
          >
            {playing ? <PauseIcon /> : <PlayIcon />}
          </button>
        )}

        {showAside && asideOpener && (
          <button
            ref={asideOpenerRef}
            type="button"
            data-horde="player-aside-opener"
            onClick={asideOpener.open}
            aria-label={asideOpener.label}
            title={asideOpener.label}
            className={`absolute right-3 top-3 z-6 flex h-8 w-8 items-center justify-center rounded-full bg-black/55 text-white transition-opacity duration-300 hover:text-video-accent focus-visible:opacity-100 ${
              controlsVisible ? "opacity-100" : "pointer-events-none opacity-0"
            }`}
          >
            <ArrowIcon className="h-4 w-4" />
          </button>
        )}

        {isMini ? (
          <MiniPlayerFrame
            title={title}
            playing={playing}
            isMobile={isMobile}
            controlsVisible={miniControlsVisible}
            togglePlay={togglePlay}
            onTogglePiP={requestPiP}
            onExpand={onExpand}
            onClose={onClose}
            onResizePointerDown={
              onMiniResize ? onMiniResizePointerDown : undefined
            }
          />
        ) : (
          <ControlBar
            visible={controlsVisible}
            isMobile={isMobile}
            touchPhone={touchPhone}
            mode={mode}
            playing={playing}
            togglePlay={togglePlay}
            current={live ? barCurrent : current}
            duration={live ? barDuration : duration}
            seekTo={live ? barSeekTo : seekTo}
            live={liveControl}
            clipRange={clipRange}
            onClipMove={onClipMove}
            onInteractionStart={onControlsInteractionStart}
            onInteractionEnd={onControlsInteractionEnd}
            scrubberRef={scrubberRef}
            videoId={videoId}
            storyboard={storyboard}
            chapters={chapters}
            hoveredChapter={hoveredChapter}
            onHoverChapter={setHoveredChapterSec}
            volume={volume}
            muted={muted}
            applyVolume={applyVolume}
            onVolumeChange={onVolumeChange}
            toggleMute={toggleMute}
            openMenu={openMenu}
            onToggleMenu={toggleMenu}
            onCloseMenu={closeMenu}
            rate={rate}
            onRateChange={setRate}
            streamType={effectiveStreamType}
            qualityChoice={qualityChoice}
            activeQuality={activeQuality}
            availableHeights={availableHeights}
            onPickQuality={pickQuality}
            ccNotice={ccNotice}
            showCaptionsButton={tracks.length > 0 || subtitlesPending}
            subtitlesPending={subtitlesPending}
            hasTracks={tracks.length > 0}
            captionsOn={Boolean(captionLang)}
            onCycleCaptions={cycleCaptions}
            castAvailable={castAvailable && !live}
            casting={casting}
            castDeviceName={castDeviceName}
            onCastClick={onCastClick}
            onTogglePiP={requestPiP}
            onToggleTheater={toggleTheater}
            onToggleWindowed={toggleWindowed}
            isNativeFullscreen={isNativeFullscreen}
            onToggleFullscreen={toggleNativeFullscreen}
          />
        )}

        <SkipNoticeChip
          notice={skip.notice}
          isMini={isMini}
          controlsVisible={controlsVisible}
          onSkip={skip.skipPromptedSegment}
          onUndo={skip.undoSkip}
        />

        {upNext && !isMini && (
          <UpNextOverlay
            upNext={upNext}
            compact={compactUpNext}
            autoplayRelated={autoplayRelated}
            onAutoplayRelatedChange={onAutoplayRelatedChange}
            onPlayNow={onPlayUpNext}
            onCancel={onCancelUpNext}
          />
        )}
      </div>
      {showAside && (
        <div
          data-horde="player-aside"
          // Room only while an open panel is in it, made and given back at
          // once: the picture never resizes over time during playback (the
          // panel slides in and out on its own).
          className="w-0 shrink-0 self-stretch has-[[data-aside-open]]:w-[min(24rem,33%)]"
        >
          {/* Out of flow, at the right edge of the player and as wide as
              the open room: what the page puts here is as tall as the
              picture, never makes the player taller and never reflows
              while the room opens. */}
          <div
            ref={asideRef}
            className="pointer-events-none absolute inset-y-0 right-0 flex w-[min(24rem,33%)] overflow-hidden"
          />
        </div>
      )}
    </div>
  );
}
