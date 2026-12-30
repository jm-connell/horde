import SafariPrepGate from "../components/SafariPrepGate";
import CompatGate from "../components/CompatGate";
import { useLibraryRendition } from "../hooks/useLibraryRendition";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "../queries/keys";
import {
  api,
  liveMasterUrl,
  previewManifestUrl,
  previewStreamUrl,
  previewSubtitleUrl,
  streamUrl,
  subtitleUrl,
  thumbnailUrl,
  VIDEOS_DELETED_EVENT,
} from "../api";
import VideoPlayer, { type ViewMode } from "../components/VideoPlayer";
import type { ClipMarkers } from "../components/videoPlayerTypes";
import type { AsideOpener } from "../components/player/playerAside";
import { loadSettings, useSettings } from "../hooks/useSettings";
import { useIsMobile, useTouchPhone } from "../hooks/useIsMobile";
import { useSponsorBlock } from "../hooks/useSponsorBlock";
import { enabledSponsorBlockCategories } from "../sponsorBlock";
import {
  dedupeSubtitleTracks,
  resolveLibraryChapters,
  youtubeThumbnailUrl,
  type Chapter,
} from "../utils";
import { watchHref } from "../utils/watchHref";
import { shouldSuspendPlaybackForWatch } from "../utils/watchHandoff";
import { resolveHotkeys } from "../hotkeys";
import {
  clampMiniPos,
  miniPlayerHostInsets,
  type MiniPos,
} from "../utils/miniPlayerLayout";
import type {
  ChannelFeedEntry,
  NextPart,
  Storyboard,
  SubtitleTrack,
  Video,
} from "../types";
import {
  isQueuedStream,
  type QueueEntry,
  withEntryAtEnd,
  withEntryFirst,
  withoutKey,
  withoutStream,
  withoutVideo,
} from "./playbackQueue";

import {
  applyMiniHostInsets,
  flipHostTransition,
  miniRectFromHost,
} from "./playback/miniHost";
import {
  isAudioOnly,
  mimeFromPath,
  streamExpandPath,
  withPlayingPosition,
} from "./playback/helpers";
import { useProgressSaver } from "../hooks/useProgressSaver";
import {
  useStreamWatchReporter,
  type WatchedStream,
} from "../hooks/useStreamWatchReporter";
import { useAccountPosition } from "../hooks/useAccountPosition";
import { getItem, getJson, removeItem, setItem, setJson } from "../storage";
import { useAuth } from "./AuthContext";
import { useToast } from "./ToastContext";
export interface StreamSession {
  url: string;
  title: string;
  channel: string | null;
  poster: string | null;
  chapters: Chapter[];
  sourceUrl?: string | null;
  /** Channel query for expand / back navigation. */
  channelParam?: string | null;
  subtitles?: SubtitleTrack[];
  /** YouTube video id of a broadcast that is live: play `/api/live` HLS. */
  liveVideoId?: string | null;
  /** YouTube's seek-preview sheets (finished videos only). */
  storyboard?: Storyboard | null;
  /** For the user's stream history (Recommended). */
  durationSec?: number | null;
  channelUrl?: string | null;
  /**
   * Start here (seconds) instead of the beginning: `?t=` on the watch page,
   * or where this account left the stream.
   */
  startSec?: number | null;
}

function watchedStream(stream: StreamSession): WatchedStream {
  return {
    url: stream.url,
    title: stream.title,
    channel: stream.channel,
    channelUrl: stream.channelUrl,
    durationSec: stream.durationSec,
    live: Boolean(stream.liveVideoId),
  };
}

export type MiniPlayerRect = {
  left: number;
  top: number;
  width: number;
  height: number;
  right: number;
  bottom: number;
};

/**
 * What is playing and how the page is laid out around it. Three contexts so a
 * component only re-renders for what it reads: the actions never change, the
 * session changes when playback does, and the layout changes while the
 * mini-player is dragged or the picture resizes.
 */
export interface PlaybackSession {
  current: Video | null;
  stream: StreamSession | null;
  /**
   * The URL of the stream whose first frame is ready, or whose loading
   * failed (null until then). The watch page holds its other requests to
   * the server until then: they would slow the start.
   */
  streamReady: string | null;
  queue: QueueEntry[];
  mode: ViewMode;
  /** True when the floating mini-player is showing (browsing away from Watch). */
  miniPlayerActive: boolean;
  /**
   * The library video that could not play because its file is not on the
   * server's disk (null once anything plays): the watch page says so.
   */
  fileMissingId: number | null;
}

export interface PlaybackLayout {
  /** Live bounds of the floating mini-player (null when not mini). */
  miniPlayerRect: MiniPlayerRect | null;
  /** True until the user drags the mini player; then it keeps that pixel position. */
  miniPlayerCornerAnchor: boolean;
  /** Pillarbox inset (px) of the visible picture inside the player box. */
  videoFrameInset: number;
  /**
   * The empty element beside the picture while the player keeps room there
   * (theater and fit window on a wide window, element fullscreen on a touch
   * screen; null otherwise): the watch page portals a stream's live chat
   * into it.
   */
  playerAside: HTMLElement | null;
}

export interface PlaybackActions {
  setMode: (mode: ViewMode) => void;
  /**
   * The chat is docked at the side (pass how to float it) or not (null).
   * While docked, standard playback shows as theater, and choosing standard
   * floats the chat.
   */
  setChatDocked: (floatChat: (() => void) | null) => void;
  /** `savedSec`: the account's saved place, when the video starts elsewhere. */
  playVideo: (
    video: Video,
    opts?: { queue?: QueueEntry[]; savedSec?: number }
  ) => void;
  playStream: (session: StreamSession) => void;
  /** Latest stream playback position (seconds). */
  getStreamPosition: () => number;
  /**
   * The stream at `url` is what plays, and its playback began while it was a
   * live broadcast (it may be showing the recording by now).
   */
  streamBeganLive: (url: string) => boolean;
  /**
   * The stream at `url` was opened anew as the finished stream it is by now:
   * what plays of it no longer counts as a playback that began live.
   */
  forgetStreamBeganLive: (url: string) => void;
  /** Live stream: seconds the playhead is behind the live edge (null if not live). */
  getStreamBehindLive: () => number | null;
  /** Show the clip being picked on the stream's seek bar (null hides it). */
  setClipMarkers: (markers: ClipMarkers | null) => void;
  /**
   * Nothing plays by itself after this video, until the function returned is
   * called: something is being filled in beside it (`useHoldUpNext`).
   */
  holdUpNext: () => () => void;
  /**
   * What goes beside the picture (`playerAside`) is closed: the player shows
   * an arrow that opens it (null: nothing to open).
   */
  setAsideOpener: (opener: AsideOpener | null) => void;
  /** Latest library playback position (seconds). */
  getCurrentPosition: () => number;
  addToQueue: (entry: QueueEntry) => void;
  playNext: (entry: QueueEntry) => void;
  /** Remove by `queueKey(entry)`. */
  removeFromQueue: (key: string) => void;
  reorderQueue: (from: number, to: number) => void;
  clearQueue: () => void;
  close: () => void;
  /**
   * Abort the live media session when Watch is loading a different video
   * so the new preview can fetch without waiting on the current stream.
   */
  suspendPlaybackMedia: (next: {
    streamUrl?: string | null;
    videoId?: number | null;
  }) => void;
  registerDock: (el: HTMLElement | null) => void;
  /** Patch the playing library video when metadata refreshes (same id). */
  updateCurrentVideo: (video: Video) => void;
  /** Replace the chapters of the playing stream (e.g. AI chapters), if it is `url`. */
  setStreamChapters: (url: string, chapters: Chapter[]) => void;
}

const SessionCtx = createContext<PlaybackSession | null>(null);
const LayoutCtx = createContext<PlaybackLayout | null>(null);
const ActionsCtx = createContext<PlaybackActions | null>(null);

const QUEUE_KEY = "horde.queue";
const MINI_WIDTH_KEY = "horde.mini-width";

/** Until it is resized by hand: on a tablet it leaves the page usable too. */
function defaultMiniWidth(isMobile: boolean): number {
  return isMobile ? 224 : Math.min(704, Math.round(window.innerWidth * 0.55));
}

function loadMiniWidth(): number | null {
  const raw = getItem(MINI_WIDTH_KEY);
  if (!raw) return null;
  const n = Number(raw);
  return Number.isFinite(n) && n >= 160 && n <= 960 ? n : null;
}

/** The queue as this tab kept it, with the account it belongs to. */
interface KeptQueue {
  owner: number | undefined;
  queue: QueueEntry[];
}

function loadQueue(owner: number | undefined): QueueEntry[] {
  const kept = getJson<KeptQueue | null>(
    QUEUE_KEY,
    (v): v is KeptQueue =>
      typeof v === "object" &&
      v !== null &&
      "queue" in v &&
      Array.isArray(v.queue),
    null,
    "session"
  );
  return kept?.owner === owner ? (kept?.queue ?? []) : [];
}

export function PlaybackProvider({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate();
  const [settings, updateSettings] = useSettings();
  const hotkeys = useMemo(
    () => resolveHotkeys(settings.hotkeys),
    [settings.hotkeys]
  );
  const isMobile = useIsMobile();
  const touchPhone = useTouchPhone();
  const [current, setCurrent] = useState<Video | null>(null);
  const [stream, setStream] = useState<StreamSession | null>(null);
  const [streamReady, setStreamReady] = useState<string | null>(null);
  const owner = useAuth().user?.id;
  const [queue, setQueue] = useState<QueueEntry[]>(() => loadQueue(owner));
  const [dock, setDock] = useState<HTMLElement | null>(null);
  const [mode, setModeState] = useState<ViewMode>(
    () => loadSettings().playbackMode
  );
  const [miniWidth, setMiniWidthState] = useState<number | null>(loadMiniWidth);
  // Session-only; always starts bottom-right when a miniplayer opens after close.
  const [miniPos, setMiniPosState] = useState<MiniPos | null>(null);
  const miniPosLiveRef = useRef<MiniPos | null>(null);
  const [miniCornerAnchor, setMiniCornerAnchor] = useState(true);
  const streamPosRef = useRef(0);
  const streamBehindLiveRef = useRef<number | null>(null);
  const [clipMarkers, setClipMarkers] = useState<ClipMarkers | null>(null);
  const [asideOpener, setAsideOpener] = useState<AsideOpener | null>(null);
  const libraryPosRef = useRef(0);
  const recentWatchedRef = useRef<number[]>([]);
  const currentRef = useRef<Video | null>(null);
  const streamRef = useRef<StreamSession | null>(null);
  currentRef.current = current;
  streamRef.current = stream;
  const [miniPlayerRect, setMiniPlayerRect] = useState<MiniPlayerRect | null>(
    null
  );
  const [videoFrameInset, setVideoFrameInset] = useState(0);
  const [playerAside, setPlayerAside] = useState<HTMLElement | null>(null);
  const [mediaSuspended, setMediaSuspended] = useState(false);
  const [fileMissingId, setFileMissingId] = useState<number | null>(null);

  const setMiniWidth = useCallback((w: number | null) => {
    setMiniWidthState(w);
    if (w == null) removeItem(MINI_WIDTH_KEY);
    else setItem(MINI_WIDTH_KEY, String(w));
  }, []);

  const setMiniPos = useCallback((pos: MiniPos | null) => {
    setMiniPosState(pos);
    miniPosLiveRef.current = pos;
  }, []);

  // How to float the docked chat (null while it is not docked).
  const floatChatRef = useRef<(() => void) | null>(null);
  // Persist the chosen view mode so it is remembered across sessions.
  const setMode = useCallback(
    (next: ViewMode) => {
      // Leaving the theater the docked chat forces: float the chat too.
      if (next === "standard") floatChatRef.current?.();
      setModeState(next);
      updateSettings({ playbackMode: next });
    },
    [updateSettings]
  );

  // With the chat docked at the side the page is narrow, so a standard
  // player (video beside the related list) shows as theater instead; the
  // saved choice is untouched and comes back when the chat floats again.
  const [chatDocked, setChatDockedState] = useState(false);
  const setChatDocked = useCallback((floatChat: (() => void) | null) => {
    floatChatRef.current = floatChat;
    setChatDockedState(floatChat !== null);
  }, []);
  const shownMode: ViewMode =
    chatDocked && mode === "standard" ? "theater" : mode;
  // A phone always has the inline standard layout. A small window on a
  // computer has it too, but can fill itself with the player (fit window).
  const effectiveMode: ViewMode = touchPhone ? "standard" : shownMode;

  const hostRef = useRef<HTMLDivElement | null>(null);
  if (hostRef.current === null) {
    hostRef.current = document.createElement("div");
  }

  const activeSession = Boolean(current || stream);

  // Persist the watch position for this account (throttled; see the hook).
  const streamPlayingRef = useRef(false);
  streamPlayingRef.current = stream !== null;
  const { noteSaved, startPosition, maySave } = useAccountPosition({
    currentRef,
    streamPlayingRef,
    hostRef,
    livePositionRef: libraryPosRef,
  });
  const progressSaver = useProgressSaver(noteSaved);
  const streamWatch = useStreamWatchReporter();
  // A stream's last position is sent when another one (or a library video)
  // starts, which also ends a playback that began live (see the reporter).
  // Its cached details hold the position it was opened at: drop them,
  // so opening it again asks the server where it was left. A watch page still
  // showing them (about to navigate away) keeps them, or it would load them
  // again and restart the stream.
  const queryClient = useQueryClient();
  const playingStreamUrl = stream?.url;
  useEffect(
    () => () => {
      streamWatch.end(playingStreamUrl);
      if (playingStreamUrl) {
        queryClient.removeQueries({
          queryKey: queryKeys.preview.meta(playingStreamUrl),
          type: "inactive",
        });
      }
    },
    [playingStreamUrl, streamWatch, queryClient]
  );

  useEffect(() => {
    setJson(QUEUE_KEY, { owner, queue } satisfies KeptQueue, "session");
  }, [owner, queue]);

  // Move the persistent player node into the watch dock, body (windowed), or a
  // floating mini-player while browsing. Using appendChild (not portal
  // re-targeting) keeps the <video> element alive so playback never restarts.
  // A layout effect, as is the dock's registration (Watch.tsx): leaving the
  // watch page takes the dock out of the document with the player in it, and
  // the browser pauses a video that is still out when the task ends.
  const prevHostStateRef = useRef<
    "windowed" | "dock" | "mini" | "hidden" | null
  >(null);
  useLayoutEffect(() => {
    const host = hostRef.current!;
    const nextState: "windowed" | "dock" | "mini" | "hidden" =
      !touchPhone && mode === "windowed" && activeSession
        ? "windowed"
        : dock && activeSession
          ? "dock"
          : activeSession
            ? "mini"
            : "hidden";
    const prevState = prevHostStateRef.current;
    // Only FLIP the dock <-> fullscreen "fit" jump; other transitions (e.g.
    // into/out of the floating mini player) already animate via their own
    // inset/position styles.
    const shouldFlip =
      (prevState === "dock" && nextState === "windowed") ||
      (prevState === "windowed" && nextState === "dock");
    const beforeRect = shouldFlip ? host.getBoundingClientRect() : null;
    // A node that is moved loses the focus inside it, also when it is put
    // where it already was: only move it when it has to, and give focus back.
    const moveTo = (parent: HTMLElement) => {
      if (host.parentElement === parent && prevState === nextState) return;
      const focused = document.activeElement;
      const shown =
        focused instanceof HTMLElement &&
        host.contains(focused) &&
        focused.matches(":focus-visible");
      parent.appendChild(host);
      if (shown) focused.focus({ preventScroll: true });
    };

    if (nextState === "windowed") {
      moveTo(document.body);
      host.className = "fixed inset-0 z-50";
      host.style.width = "";
      host.style.maxWidth = "";
      host.style.left = "";
      host.style.top = "";
      host.style.right = "";
      host.style.bottom = "";
    } else if (nextState === "dock") {
      moveTo(dock!);
      host.className = "h-full w-full";
      host.style.width = "";
      host.style.maxWidth = "";
      host.style.left = "";
      host.style.top = "";
      host.style.right = "";
      host.style.bottom = "";
      host.style.height = "";
    } else if (nextState === "mini") {
      moveTo(document.body);
      const width = miniWidth ?? defaultMiniWidth(isMobile);
      const pos = miniPosLiveRef.current ?? miniPos;
      const heightGuess = width * (9 / 16);
      host.style.width = `${width}px`;
      host.style.maxWidth = isMobile ? "70vw" : "calc(100vw - 2rem)";
      // Insets must be in the style attribute *before* `position: fixed`.
      // Measuring while fixed with auto insets snapshots the static
      // position as used left/top, which then ignore window resize.
      applyMiniHostInsets(
        host,
        miniPlayerHostInsets(pos, { width, height: heightGuess }, isMobile)
      );
      host.className =
        "fixed z-40 overflow-hidden rounded-xl shadow-2xl ring-1 ring-ink-700";
      if (pos) {
        const height = host.getBoundingClientRect().height || heightGuess;
        applyMiniHostInsets(
          host,
          miniPlayerHostInsets(pos, { width, height }, isMobile)
        );
      }
    } else {
      host.className = "hidden";
      host.style.width = "";
      host.style.maxWidth = "";
      host.style.left = "";
      host.style.top = "";
      host.style.right = "";
      host.style.bottom = "";
    }

    if (beforeRect) flipHostTransition(host, beforeRect);
    prevHostStateRef.current = nextState;
  }, [
    dock,
    current,
    stream,
    activeSession,
    isMobile,
    touchPhone,
    mode,
    miniWidth,
    miniPos,
  ]);

  const miniPlayerActive = Boolean(
    activeSession && !dock && !(!touchPhone && mode === "windowed")
  );
  const isMiniRef = useRef(miniPlayerActive);
  isMiniRef.current = miniPlayerActive;

  // Publish mini-player bounds so floating UI (download panel / queue) can avoid it.
  useEffect(() => {
    const host = hostRef.current;
    if (!host || !miniPlayerActive) {
      setMiniPlayerRect(null);
      return;
    }

    const publish = () => {
      const next = miniRectFromHost(host);
      if (next) setMiniPlayerRect(next);
    };

    const onWindowResize = () => {
      const width = miniWidth ?? defaultMiniWidth(isMobile);
      host.style.width = `${width}px`;
      const height = host.getBoundingClientRect().height || width * (9 / 16);
      const pos = miniPosLiveRef.current;
      if (pos) {
        const clamped = clampMiniPos(pos.left, pos.top, width, height);
        applyMiniHostInsets(
          host,
          miniPlayerHostInsets(clamped, { width, height }, isMobile)
        );
        if (clamped.left !== pos.left || clamped.top !== pos.top) {
          miniPosLiveRef.current = clamped;
          setMiniPosState(clamped);
        }
      } else {
        applyMiniHostInsets(
          host,
          miniPlayerHostInsets(null, { width, height }, isMobile)
        );
      }
      publish();
    };

    publish();
    const ro = new ResizeObserver(publish);
    ro.observe(host);
    window.addEventListener("resize", onWindowResize, { passive: true });
    window.visualViewport?.addEventListener("resize", onWindowResize, {
      passive: true,
    });
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", onWindowResize);
      window.visualViewport?.removeEventListener("resize", onWindowResize);
    };
  }, [
    miniPlayerActive,
    miniWidth,
    miniPos,
    current?.id,
    stream?.url,
    isMobile,
  ]);

  // Hide page scroll while windowed fullscreen is active.
  useEffect(() => {
    if (!touchPhone && mode === "windowed" && activeSession) {
      document.body.style.overflow = "hidden";
      return () => {
        document.body.style.overflow = "";
      };
    }
  }, [touchPhone, mode, activeSession]);

  useEffect(() => {
    const host = hostRef.current!;
    return () => {
      host.remove();
    };
  }, []);

  const playVideo = useCallback(
    (opened: Video, opts?: { queue?: QueueEntry[]; savedSec?: number }) => {
      const from = startPosition(opened, opts?.savedSec);
      const video =
        from === opened.last_position_sec
          ? opened
          : { ...opened, last_position_sec: from };
      setMediaSuspended(false);
      setFileMissingId(null);
      setCurrent((prev) => {
        if (prev?.id != null && prev.id !== video.id) {
          recentWatchedRef.current = [
            prev.id,
            ...recentWatchedRef.current.filter((id) => id !== prev.id),
          ].slice(0, 12);
        }
        return video;
      });
      setStream(null);
      streamPosRef.current = 0;
      streamBehindLiveRef.current = null;
      libraryPosRef.current = video.last_position_sec || 0;
      if (opts?.queue) {
        setQueue(withoutVideo(opts.queue, video.id));
      } else {
        setQueue((q) => withoutVideo(q, video.id));
      }
    },
    [startPosition]
  );

  const playStream = useCallback((session: StreamSession) => {
    setStreamReady((ready) => (ready === session.url ? ready : null));
    setCurrent(null);
    setMediaSuspended(false);
    streamPosRef.current = 0;
    streamBehindLiveRef.current = null;
    libraryPosRef.current = 0;
    setStream(session);
    setQueue((q) => withoutStream(q, session.url));
  }, []);

  const getStreamPosition = useCallback(() => streamPosRef.current, []);
  const streamBeganLive = useCallback(
    (url: string) => streamWatch.beganLive(url),
    [streamWatch]
  );
  const forgetStreamBeganLive = useCallback(
    (url: string) => {
      if (streamWatch.beganLive(url)) streamWatch.end(url);
    },
    [streamWatch]
  );
  const getStreamBehindLive = useCallback(
    () => (streamRef.current?.liveVideoId ? streamBehindLiveRef.current : null),
    []
  );
  const handleLiveBehind = useCallback((sec: number) => {
    streamBehindLiveRef.current = sec;
  }, []);
  const getCurrentPosition = useCallback(() => libraryPosRef.current, []);

  const addToQueue = useCallback((entry: QueueEntry) => {
    setQueue((q) => withEntryAtEnd(q, entry));
  }, []);

  const playNext = useCallback((entry: QueueEntry) => {
    setQueue((q) => withEntryFirst(q, entry));
  }, []);

  const removeFromQueue = useCallback((key: string) => {
    setQueue((q) => withoutKey(q, key));
  }, []);

  const reorderQueue = useCallback((from: number, to: number) => {
    setQueue((q) => {
      if (
        from === to ||
        from < 0 ||
        to < 0 ||
        from >= q.length ||
        to >= q.length
      ) {
        return q;
      }
      const next = [...q];
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return next;
    });
  }, []);

  const clearQueue = useCallback(() => setQueue([]), []);

  const close = useCallback(() => {
    setCurrent(null);
    setStream(null);
    setMediaSuspended(false);
    streamPosRef.current = 0;
    streamBehindLiveRef.current = null;
    libraryPosRef.current = 0;
    setDock(null);
    setMiniPos(null);
    setMiniCornerAnchor(true);
  }, [setMiniPos]);

  // The watch page takes it from here; anywhere else the player just goes, so
  // say why.
  const { showError } = useToast();
  const handleFileMissing = useCallback(
    (video: Video) => {
      close();
      setFileMissingId(video.id);
      if (!dock) {
        showError(`“${video.title}” stopped: its file isn't on this server.`);
      }
    },
    [close, dock, showError]
  );

  // A deleted video stops at once, wherever it is playing.
  useEffect(() => {
    const onDeleted = (e: Event) => {
      const { ids } = (e as CustomEvent<{ ids: number[] }>).detail;
      const playing = currentRef.current?.id;
      if (playing != null && ids.includes(playing)) close();
    };
    window.addEventListener(VIDEOS_DELETED_EVENT, onDeleted);
    return () => window.removeEventListener(VIDEOS_DELETED_EVENT, onDeleted);
  }, [close]);

  const suspendPlaybackMedia = useCallback(
    (next: { streamUrl?: string | null; videoId?: number | null }) => {
      if (
        !shouldSuspendPlaybackForWatch({
          playingStreamUrl: streamRef.current?.url,
          playingVideoId: currentRef.current?.id,
          nextStreamUrl: next.streamUrl,
          nextVideoId: next.videoId,
        })
      ) {
        return;
      }
      setMediaSuspended(true);
    },
    []
  );

  const queueRef = useRef(queue);
  queueRef.current = queue;
  /** What is playing now, so a late up-next answer for an earlier item is dropped. */
  const playingKey = stream
    ? `s:${stream.url}`
    : current
      ? `v:${current.id}`
      : "";
  const playingKeyRef = useRef(playingKey);
  playingKeyRef.current = playingKey;

  // A related library video, or the channel's next part (maybe not downloaded).
  const [upNext, setUpNext] = useState<QueueEntry | null>(null);
  const [upNextSeconds, setUpNextSeconds] = useState<number | null>(null);
  /** Under the up-next title ("Next part", "Not downloaded"), if anything. */
  const [upNextNote, setUpNextNote] = useState<string | null>(null);
  const upNextTimer = useRef<number | null>(null);
  /** Streams finished lately, so related autoplay does not loop between two. */
  const recentStreamsRef = useRef<string[]>([]);

  const clearUpNext = useCallback(() => {
    if (upNextTimer.current !== null) {
      window.clearInterval(upNextTimer.current);
      upNextTimer.current = null;
    }
    setUpNext(null);
    setUpNextSeconds(null);
    setUpNextNote(null);
  }, []);

  useEffect(() => {
    clearUpNext();
  }, [current?.id, stream?.url, clearUpNext]);

  // Turning autoplay off mid-countdown cancels the overlay.
  useEffect(() => {
    if (!settings.autoplayRelated) clearUpNext();
  }, [settings.autoplayRelated, clearUpNext]);

  const playSuggested = useCallback(
    (video: QueueEntry) => {
      clearUpNext();
      if (isQueuedStream(video)) {
        // Not downloaded (or only known by its link): the watch page plays it.
        navigate(video.href);
        return;
      }
      setStream(null);
      setMediaSuspended(false);
      libraryPosRef.current = 0;
      setCurrent(video);
      setQueue((q) => withoutVideo(q, video.id));
      navigate(`/watch/${video.id}`);
    },
    [clearUpNext, navigate]
  );

  /** The video is at its end, so another may start by itself. */
  const atEnd = useRef(false);
  const cancelUpNext = useCallback(() => {
    atEnd.current = false;
    clearUpNext();
  }, [clearUpNext]);

  /** How many ask that nothing starts by itself. */
  const holds = useRef(0);
  const holdUpNext = useCallback(() => {
    holds.current += 1;
    clearUpNext();
    return () => {
      holds.current -= 1;
    };
  }, [clearUpNext]);

  const startUpNextCountdown = useCallback(
    (video: QueueEntry, note: string | null = null) => {
      clearUpNext();
      if (!atEnd.current || holds.current > 0) return;
      // Beside another page the card is not shown, and nobody asked to leave.
      if (isMiniRef.current) return;
      setUpNext(video);
      setUpNextNote(note);
      setUpNextSeconds(8);
      upNextTimer.current = window.setInterval(() => {
        setUpNextSeconds((s) => {
          if (s == null || s <= 1) {
            if (upNextTimer.current !== null) {
              window.clearInterval(upNextTimer.current);
              upNextTimer.current = null;
            }
            playSuggested(video);
            return null;
          }
          return s - 1;
        });
      }, 1000);
    },
    [clearUpNext, playSuggested]
  );

  const advance = useCallback(() => {
    const [next, ...rest] = queueRef.current;
    if (!next) return;
    // Beside another page the queue goes on in the mini player. A stream only
    // plays on its own page: it waits in the queue.
    const mini = isMiniRef.current;
    if (mini && isQueuedStream(next)) return;
    setQueue(rest);
    if (isQueuedStream(next)) {
      // The watch page loads it and starts playback, as when its card is opened.
      navigate(next.href);
      return;
    }
    setStream(null);
    setMediaSuspended(false);
    setCurrent(next);
    if (!mini) navigate(`/watch/${next.id}`);
  }, [navigate]);

  // Reset saved progress when a video finishes so it leaves Continue watching.
  // Queue advances immediately; otherwise optionally show related up-next.
  const handleEnded = useCallback(() => {
    atEnd.current = true;
    const endedKey = playingKeyRef.current;
    /** A not-downloaded (or downloaded) catalog entry as an up-next pick. */
    const streamEntry = (entry: ChannelFeedEntry): QueueEntry | null => {
      const href = watchHref(entry, entry.channel ?? "");
      if (!href) return null;
      return {
        queue_kind: "stream",
        url: entry.url,
        href,
        title: entry.title || "Untitled",
        channel: entry.channel ?? null,
        thumbnail: youtubeThumbnailUrl(entry.id, entry.thumbnail_url),
        duration: entry.duration ?? null,
      };
    };
    /** Count down to the next part, when there is one and nothing is queued. */
    const playNextPart = (
      found: Promise<NextPart>,
      exclude: Set<number>,
      otherwise: () => void
    ) =>
      found
        .then(({ entry, numbered }) => {
          if (queueRef.current.length > 0) return;
          if (playingKeyRef.current !== endedKey) return;
          const next = entry ? streamEntry(entry) : null;
          if (
            !entry ||
            !next ||
            (entry.video_id != null && exclude.has(entry.video_id))
          ) {
            otherwise();
            return;
          }
          const missing = entry.video_id == null;
          // Without a number to count by it is a suggestion like any other.
          const plain = missing ? "Not downloaded" : null;
          const part = missing ? "Next part · not downloaded" : "Next part";
          startUpNextCountdown(next, numbered ? part : plain);
        })
        .catch(otherwise);

    if (stream) {
      // A not-downloaded video goes to the stream history and the queue
      // still moves on. Its up-next is only the series' next part.
      streamWatch.finish(watchedStream(stream));
      const endedUrl = stream.url;
      recentStreamsRef.current = [
        endedUrl,
        ...recentStreamsRef.current.filter((u) => u !== endedUrl),
      ].slice(0, 12);
      if (holds.current > 0) return;
      if (queueRef.current.length > 0) {
        advance();
        return;
      }
      if (!settings.autoplayRelated || stream.liveVideoId) return;
      const recent = new Set(recentStreamsRef.current);
      // No next part: the first related video not streamed lately (and not live).
      const playStreamRelated = () => {
        api
          .getStreamRelated(endedUrl, 12)
          .then(({ items }) => {
            if (queueRef.current.length > 0) return;
            if (playingKeyRef.current !== endedKey) return;
            for (const entry of items) {
              if (recent.has(entry.url)) continue;
              if (entry.live_status === "is_live") continue;
              if (entry.live_status === "is_upcoming") continue;
              const next = streamEntry(entry);
              if (!next) continue;
              startUpNextCountdown(
                next,
                entry.video_id == null ? "Not downloaded" : null
              );
              return;
            }
          })
          .catch(() => undefined);
      };
      void playNextPart(
        api.getStreamNextPart(endedUrl),
        new Set(),
        playStreamRelated
      );
      return;
    }
    if (current) {
      progressSaver.finish(current.id);
      recentWatchedRef.current = [
        current.id,
        ...recentWatchedRef.current.filter((id) => id !== current.id),
      ].slice(0, 12);
    }
    if (holds.current > 0) return;
    if (queueRef.current.length > 0) {
      advance();
      return;
    }
    if (!current) return;
    const endedId = current.id;
    const exclude = new Set(recentWatchedRef.current);
    exclude.add(endedId);
    if (!settings.autoplayRelated) return;
    const playRelated = () => {
      api
        .getRelatedVideos(endedId, 12)
        .then((rows) => {
          if (queueRef.current.length > 0) return;
          if (playingKeyRef.current !== endedKey) return;
          const next = rows.find((v) => !exclude.has(v.id));
          if (next) startUpNextCountdown(next);
        })
        .catch(() => undefined);
    };
    // The channel's next upload first, when it clearly continues the series;
    // otherwise a related video as before.
    void playNextPart(api.getNextPart(endedId), exclude, playRelated);
  }, [
    current,
    stream,
    progressSaver,
    streamWatch,
    advance,
    startUpNextCountdown,
    settings.autoplayRelated,
  ]);

  const registerDock = useCallback((el: HTMLElement | null) => setDock(el), []);

  const libraryChapters = resolveLibraryChapters(
    current ?? { description: null }
  );
  const sponsorSegments = useSponsorBlock(
    current?.source_url ?? null,
    current?.file_path ?? "",
    settings.sponsorBlockEnabled && !stream,
    enabledSponsorBlockCategories(settings.sponsorBlockCategories)
  );

  const updateCurrentVideo = useCallback((video: Video) => {
    setCurrent((prev) =>
      prev?.id === video.id ? withPlayingPosition(prev, video) : prev
    );
  }, []);

  // Kept apart from `stream` so a later playStream() for the same stream
  // (e.g. a changed channel param) cannot overwrite it.
  const [streamChaptersOverride, setStreamChaptersOverride] = useState<{
    url: string;
    chapters: Chapter[];
  } | null>(null);
  const setStreamChapters = useCallback((url: string, chapters: Chapter[]) => {
    setStreamChaptersOverride((prev) =>
      prev?.url === url && prev.chapters === chapters ? prev : { url, chapters }
    );
  }, []);

  const refreshCurrentVideo = useCallback(() => {
    if (!current) return;
    api
      .getVideo(current.id)
      .then(updateCurrentVideo)
      .catch(() => undefined);
  }, [current, updateCurrentVideo]);

  const pollCurrentVideo =
    !!current &&
    !stream &&
    (!!current.subtitles_pending ||
      !!current.processing_chapters ||
      !!current.processing_summary);

  useEffect(() => {
    if (!pollCurrentVideo) return;
    const timer = window.setInterval(refreshCurrentVideo, 3000);
    return () => window.clearInterval(timer);
  }, [pollCurrentVideo, refreshCurrentVideo]);

  const session = useMemo<PlaybackSession>(
    () => ({
      current,
      stream,
      streamReady,
      queue,
      mode: effectiveMode,
      miniPlayerActive,
      fileMissingId,
    }),
    [
      current,
      stream,
      streamReady,
      queue,
      effectiveMode,
      miniPlayerActive,
      fileMissingId,
    ]
  );
  const layout = useMemo<PlaybackLayout>(
    () => ({
      miniPlayerRect,
      miniPlayerCornerAnchor: miniCornerAnchor,
      videoFrameInset,
      playerAside,
    }),
    [miniPlayerRect, miniCornerAnchor, videoFrameInset, playerAside]
  );
  const actions = useMemo<PlaybackActions>(
    () => ({
      setMode,
      setChatDocked,
      playVideo,
      playStream,
      getStreamPosition,
      streamBeganLive,
      forgetStreamBeganLive,
      getStreamBehindLive,
      setClipMarkers,
      holdUpNext,
      setAsideOpener,
      getCurrentPosition,
      addToQueue,
      playNext,
      removeFromQueue,
      reorderQueue,
      clearQueue,
      close,
      suspendPlaybackMedia,
      registerDock,
      updateCurrentVideo,
      setStreamChapters,
    }),
    [
      setMode,
      setChatDocked,
      playVideo,
      playStream,
      getStreamPosition,
      streamBeganLive,
      forgetStreamBeganLive,
      getStreamBehindLive,
      setClipMarkers,
      holdUpNext,
      setAsideOpener,
      getCurrentPosition,
      addToQueue,
      playNext,
      removeFromQueue,
      reorderQueue,
      clearQueue,
      close,
      suspendPlaybackMedia,
      registerDock,
      updateCurrentVideo,
      setStreamChapters,
    ]
  );

  const handleMiniResize = useCallback(
    (width: number, origin: { left: number; top: number; height: number }) => {
      const host = hostRef.current;
      const height = origin.height || width * (9 / 16);
      if (host) host.style.width = `${width}px`;
      setMiniWidth(width);
      // Still corner-anchored: only the width changes. CSS right/bottom keep
      // the frame in the corner through both this resize and window resizes.
      if (!miniPosLiveRef.current) {
        if (host) {
          applyMiniHostInsets(
            host,
            miniPlayerHostInsets(null, { width, height }, isMobile)
          );
          const next = miniRectFromHost(host);
          if (next) setMiniPlayerRect(next);
        }
        return;
      }
      const clamped = clampMiniPos(origin.left, origin.top, width, height);
      if (host) {
        applyMiniHostInsets(
          host,
          miniPlayerHostInsets(clamped, { width, height }, isMobile)
        );
      }
      miniPosLiveRef.current = clamped;
      setMiniPos(clamped);
      setMiniPlayerRect({
        left: clamped.left,
        top: clamped.top,
        width,
        height,
        right: clamped.left + width,
        bottom: clamped.top + height,
      });
    },
    [setMiniWidth, setMiniPos, isMobile]
  );

  const handleMiniMove = useCallback(
    (left: number, top: number) => {
      const host = hostRef.current;
      if (!host) return;
      const width = host.offsetWidth || miniWidth || defaultMiniWidth(isMobile);
      const height = host.offsetHeight || width * (9 / 16);
      const clamped = clampMiniPos(left, top, width, height);
      applyMiniHostInsets(
        host,
        miniPlayerHostInsets(clamped, { width, height }, isMobile)
      );
      miniPosLiveRef.current = clamped;
      setMiniCornerAnchor(false);
      setMiniPlayerRect({
        left: clamped.left,
        top: clamped.top,
        width,
        height,
        right: clamped.left + width,
        bottom: clamped.top + height,
      });
    },
    [miniWidth, isMobile]
  );

  const handleMiniMoveEnd = useCallback(() => {
    if (miniPosLiveRef.current) {
      setMiniPos(miniPosLiveRef.current);
    }
  }, [setMiniPos]);

  const libraryRendition = useLibraryRendition(
    current,
    settings.downloadVideoCodec,
    updateCurrentVideo,
    handleFileMissing
  );

  // Query params bust the browser cache when the stored file is replaced.
  const streamSrc =
    current == null || libraryRendition.rendition == null
      ? ""
      : libraryRendition.rendition === "compat"
        ? `${streamUrl(current.id, "compat")}&s=${current.compat_size ?? 0}`
        : `${streamUrl(current.id)}?s=${current.file_size ?? 0}&h=${current.height_px ?? 0}`;
  const compatBlocked =
    current != null &&
    !libraryRendition.checking &&
    !libraryRendition.safariPreparing &&
    libraryRendition.rendition == null;

  const upNextProps = {
    upNext: upNext
      ? {
          title: upNext.title,
          channel: upNext.channel,
          poster: isQueuedStream(upNext)
            ? upNext.thumbnail
            : thumbnailUrl(upNext),
          note: upNextNote,
          seconds: upNextSeconds ?? 0,
        }
      : null,
    onCancelUpNext: cancelUpNext,
    onPlayUpNext: upNext ? () => playSuggested(upNext) : undefined,
    autoplayRelated: settings.autoplayRelated,
    onAutoplayRelatedChange: (enabled: boolean) =>
      updateSettings({ autoplayRelated: enabled }),
  };

  // Distinct keys so DASH (Shaka/MSE) does not reuse the same VideoPlayer
  // instance as library progressive playback, or as a different preview URL.
  // Updating src in place leaves MediaSource attached and hangs on a spinner.
  const playerPortal =
    current != null ? (
      <VideoPlayer
        key="library"
        src={streamSrc}
        videoId={current.id}
        hasCompat={Boolean(current.has_compat)}
        mimeType={
          libraryRendition.rendition === "compat"
            ? "video/mp4"
            : mimeFromPath(current.file_path)
        }
        blockingOverlay={
          libraryRendition.safariRewriting ? (
            <SafariPrepGate prep={libraryRendition.safariPrep} isMini={!dock} />
          ) : compatBlocked ? (
            <CompatGate
              video={current}
              compat={libraryRendition.compat}
              originalFailed={libraryRendition.originalFailed}
              isMini={!dock}
              onRequest={libraryRendition.requestCompat}
              onForceOriginal={libraryRendition.forceOriginal}
              copyCap={settings.compatCopyResolution === "source" ? 2160 : 1080}
            />
          ) : undefined
        }
        onSourceError={libraryRendition.handleOriginalError}
        poster={thumbnailUrl(current)}
        audioOnly={isAudioOnly(current)}
        aspect={
          current.width_px && current.height_px
            ? current.width_px / current.height_px
            : null
        }
        mode={effectiveMode}
        onModeChange={setMode}
        variant={dock ? "full" : "mini"}
        title={current.title}
        tracks={dedupeSubtitleTracks(current.subtitles).map((t) => ({
          lang: t.lang,
          src: subtitleUrl(current.id, t.lang),
        }))}
        onEnded={handleEnded}
        onExpand={() => navigate(`/watch/${current.id}`)}
        onClose={close}
        subtitleSize={settings.subtitleSize}
        subtitleLeft={settings.subtitleLeft}
        subtitleOffset={settings.subtitleOffset}
        onSubtitlePositionChange={(left, offset) =>
          updateSettings({ subtitleLeft: left, subtitleOffset: offset })
        }
        defaultRate={settings.defaultPlaybackRate}
        volume={settings.volume}
        onVolumeChange={(v) => updateSettings({ volume: v })}
        initialPosition={current.last_position_sec}
        onProgress={(sec) => {
          libraryPosRef.current = sec;
          if (maySave(current, sec)) {
            progressSaver.report(current.id, sec, current.duration_sec);
          }
        }}
        chapters={libraryChapters}
        sponsorSegments={sponsorSegments}
        sponsorShowNotice={settings.sponsorBlockShowNotice}
        sponsorSkipMode={settings.sponsorBlockSkipMode}
        subtitlesPending={current.subtitles_pending}
        onSubtitlesRefresh={refreshCurrentVideo}
        miniWidth={miniWidth}
        onMiniResize={handleMiniResize}
        onMiniMove={handleMiniMove}
        onMiniMoveEnd={handleMiniMoveEnd}
        {...upNextProps}
        singleKeyShortcuts={settings.playerShortcuts}
        hotkeys={hotkeys}
        onFrameInsetChange={setVideoFrameInset}
        onAside={setPlayerAside}
        asideOpener={asideOpener}
        mediaSuspended={mediaSuspended}
        clipMarkers={clipMarkers}
      />
    ) : stream != null ? (
      <VideoPlayer
        key={`stream:${stream.url}`}
        src={
          stream.liveVideoId
            ? liveMasterUrl(stream.liveVideoId)
            : previewManifestUrl(stream.url)
        }
        streamType="dash"
        live={Boolean(stream.liveVideoId)}
        progressiveFallbackSrc={previewStreamUrl(stream.url)}
        initialPosition={stream.startSec ?? 0}
        mimeType={
          stream.liveVideoId
            ? "application/vnd.apple.mpegurl"
            : "application/dash+xml"
        }
        poster={stream.poster}
        mode={effectiveMode}
        onModeChange={setMode}
        variant={dock ? "full" : "mini"}
        title={stream.title}
        tracks={dedupeSubtitleTracks(stream.subtitles ?? []).map((t) => ({
          lang: t.lang,
          src: previewSubtitleUrl(stream.url, t.lang),
        }))}
        onEnded={handleEnded}
        // The watch page goes on with this playback (`useWatchVideo`).
        onExpand={() =>
          navigate(streamExpandPath(stream), { state: { samePlayback: true } })
        }
        onClose={close}
        subtitleSize={settings.subtitleSize}
        subtitleLeft={settings.subtitleLeft}
        subtitleOffset={settings.subtitleOffset}
        onSubtitlePositionChange={(left, offset) =>
          updateSettings({ subtitleLeft: left, subtitleOffset: offset })
        }
        defaultRate={settings.defaultPlaybackRate}
        volume={settings.volume}
        onVolumeChange={(v) => updateSettings({ volume: v })}
        onProgress={(sec) => {
          streamPosRef.current = sec;
          streamWatch.report(watchedStream(stream), sec);
        }}
        onReady={() => setStreamReady(stream.url)}
        onLiveBehind={handleLiveBehind}
        clipMarkers={clipMarkers}
        storyboard={stream.storyboard ?? null}
        chapters={
          streamChaptersOverride?.url === stream.url
            ? streamChaptersOverride.chapters
            : stream.chapters
        }
        miniWidth={miniWidth}
        onMiniResize={handleMiniResize}
        onMiniMove={handleMiniMove}
        onMiniMoveEnd={handleMiniMoveEnd}
        {...upNextProps}
        singleKeyShortcuts={settings.playerShortcuts}
        hotkeys={hotkeys}
        onFrameInsetChange={setVideoFrameInset}
        onAside={setPlayerAside}
        asideOpener={asideOpener}
        mediaSuspended={mediaSuspended}
      />
    ) : null;

  return (
    <ActionsCtx.Provider value={actions}>
      <SessionCtx.Provider value={session}>
        <LayoutCtx.Provider value={layout}>
          {children}
          {playerPortal && createPortal(playerPortal, hostRef.current)}
        </LayoutCtx.Provider>
      </SessionCtx.Provider>
    </ActionsCtx.Provider>
  );
}

function useRequired<T>(value: T | null, hook: string): T {
  if (!value) throw new Error(`${hook} must be used within PlaybackProvider`);
  return value;
}

/** Stable: never changes, so reading it never causes a re-render. */
export function usePlaybackActions(): PlaybackActions {
  return useRequired(useContext(ActionsCtx), "usePlaybackActions");
}

export function usePlaybackSession(): PlaybackSession {
  return useRequired(useContext(SessionCtx), "usePlaybackSession");
}

export function usePlaybackLayout(): PlaybackLayout {
  return useRequired(useContext(LayoutCtx), "usePlaybackLayout");
}
