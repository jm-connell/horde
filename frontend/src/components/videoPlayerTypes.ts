import type { ReactNode } from "react";
import type { HotkeyMap } from "../hotkeys";
import type { SubtitleSize } from "../hooks/useSettings";
import type { SponsorSegment } from "../hooks/useSponsorBlock";
import type { SponsorBlockSkipMode } from "../sponsorBlock";
import type { Chapter } from "../utils";
import type { Storyboard } from "../types";
import type { AsideOpener } from "./player/playerAside";

export type ViewMode = "standard" | "theater" | "windowed";

export type StreamType = "file" | "dash";

export interface SubtitleSource {
  lang: string;
  src: string;
}

/** The video queued to start when this one ends. */
export interface UpNext {
  title: string;
  channel: string | null;
  poster: string | null;
  seconds: number;
  /** A short line under the channel, e.g. "Next part · not downloaded". */
  note?: string | null;
}

/**
 * One end of a clip being picked. A finished stream is marked on its own
 * timeline; a live one at a wall-clock instant, because "how far behind live"
 * changes every second while the clip is being picked.
 */
export type ClipMark =
  { kind: "time"; sec: number } | { kind: "live"; atMs: number };

/** The clip being picked, drawn on the seek bar (either end may be unset). */
export interface ClipMarkers {
  start: ClipMark | null;
  end: ClipMark | null;
  /** An end was dragged (or nudged with the keyboard) on the seek bar. */
  onMove?: (which: "start" | "end", mark: ClipMark) => void;
}

export interface VideoPlayerProps {
  src: string;
  /** Progressive local/remote file (default) or adaptive DASH manifest. */
  streamType?: StreamType;
  /**
   * A live broadcast: `src` is an HLS master playlist (`/api/live/...`), played
   * with the DVR window as the seek bar and a jump-to-live control. Implies
   * `streamType="dash"` (Shaka) and no progressive fallback.
   */
  live?: boolean;
  /**
   * Progressive (<=720p) URL used when DASH is unsupported or fails critically.
   * Typically `/api/preview/stream?url=...`.
   */
  progressiveFallbackSrc?: string;
  videoId?: number;
  /** The library video has an H.264 copy (cast that to a Chromecast). */
  hasCompat?: boolean;
  /** A stream's YouTube storyboard: seek previews without local sprites. */
  storyboard?: Storyboard | null;
  mimeType?: string;
  poster?: string | null;
  /** Sound and no picture: show the poster in its place and say so. */
  audioOnly?: boolean;
  /** Width / height of the picture, when known before the file is read. */
  aspect?: number | null;
  mode: ViewMode;
  onModeChange: (mode: ViewMode) => void;
  tracks?: SubtitleSource[];
  onEnded?: () => void;
  variant?: "full" | "mini";
  title?: string;
  onExpand?: () => void;
  onClose?: () => void;
  subtitleSize?: SubtitleSize;
  subtitleLeft?: number;
  subtitleOffset?: number;
  onSubtitlePositionChange?: (left: number, offset: number) => void;
  defaultRate?: number;
  volume?: number;
  onVolumeChange?: (volume: number) => void;
  initialPosition?: number;
  onProgress?: (sec: number) => void;
  /**
   * The first frame can be shown (it may wait for a tap to play), or the
   * media failed to load. Called again on later loads of the same source.
   */
  onReady?: () => void;
  /** The clip being picked, shown on the seek bar (playback is not moved). */
  clipMarkers?: ClipMarkers | null;
  /** Live: how many seconds behind the live edge the playhead is, as it changes. */
  onLiveBehind?: (sec: number) => void;
  chapters?: Chapter[];
  sponsorSegments?: SponsorSegment[];
  sponsorShowNotice?: boolean;
  sponsorSkipMode?: SponsorBlockSkipMode;
  subtitlesPending?: boolean;
  onSubtitlesRefresh?: () => void;
  miniWidth?: number | null;
  onMiniResize?: (
    width: number,
    origin: { left: number; top: number; height: number }
  ) => void;
  onMiniMove?: (left: number, top: number) => void;
  onMiniMoveEnd?: () => void;
  upNext?: UpNext | null;
  onCancelUpNext?: () => void;
  onPlayUpNext?: () => void;
  autoplayRelated?: boolean;
  /** Letter/punctuation/Space shortcuts (WCAG 2.1.4); arrows + Escape stay on. */
  singleKeyShortcuts?: boolean;
  /** Key for each shortcut; the defaults when not given. */
  hotkeys?: HotkeyMap;
  onAutoplayRelatedChange?: (enabled: boolean) => void;
  /** Fires with the pillarbox inset (px) when the picture doesn't fill its box. */
  onFrameInsetChange?: (inset: number) => void;
  /**
   * Fires with an empty element beside the picture while the player keeps
   * room there (theater and fit window on a wide window; element fullscreen on
   * a touch screen), and null otherwise: the watch page shows a stream's live
   * chat in it.
   */
  onAside?: (el: HTMLElement | null) => void;
  /**
   * What the aside holds is closed: an arrow at the picture's top right
   * opens it, wherever the player keeps that room.
   */
  asideOpener?: AsideOpener | null;
  /**
   * Unload live media (abort DASH fetches) while keeping the player shell.
   * Used so a newly clicked preview can load without waiting on the current one.
   */
  mediaSuspended?: boolean;
  /** Covers the video (e.g. "this device can't decode AV1"); src may be "". */
  blockingOverlay?: ReactNode;
  /** Library file failed to play; resolves true when the caller recovers. */
  onSourceError?: (error: MediaError | null) => Promise<boolean>;
}
