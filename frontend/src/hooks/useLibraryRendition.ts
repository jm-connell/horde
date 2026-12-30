import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamUrl, type Rendition } from "../api";
import { useAuth } from "../context/AuthContext";
import type { CompatState, Video } from "../types";
import {
  checkOriginalSupport,
  chooseRendition,
  isAppleWebkit,
  type OriginalSupport,
} from "../utils/playbackRendition";
import type { DownloadVideoCodec } from "./useSettings";

export type LibraryRenditionState = {
  /** null while checking, or when nothing playable exists for this device. */
  rendition: Rendition | null;
  checking: boolean;
  support: OriginalSupport;
  /** Sidecar job progress while the device waits on it. */
  compat: CompatState | null;
  /** True while waiting on the server's Safari prep answer or rewrite. */
  safariPreparing: boolean;
  /** True only while a rewrite is actually queued or running. */
  safariRewriting: boolean;
  safariPrep: CompatState | null;
  /** True when the original failed to play (not just predicted to). */
  originalFailed: boolean;
  requestCompat: () => void;
  /** Play the original even though the device probably cannot decode it. */
  forceOriginal: () => void;
  /** VideoPlayer onError hook: resolves true when handled here. */
  handleOriginalError: (error: MediaError | null) => Promise<boolean | string>;
};

const POLL_MS = 2000;
/** How many times a vanished Safari-prep job is re-requested before giving up. */
export const SAFARI_PREP_MAX_RETRIES = 3;

export type SafariPrepStep = "ready" | "wait" | "retry" | "fail";

/**
 * What to do with a poll result while preparing a file for Safari. `none` means the
 * job is gone (cancelled, or a different job held the slot) but the file still
 * needs prep, so ask again a few times, then fall through and let the player try.
 */
export function nextSafariPrepStep(
  status: string,
  retriesUsed: number
): SafariPrepStep {
  if (status === "ready") return "ready";
  if (status === "queued" || status === "running") return "wait";
  if (status === "none" && retriesUsed < SAFARI_PREP_MAX_RETRIES)
    return "retry";
  return "fail";
}

/**
 * Why an original failed to play: the device cannot decode or read the format,
 * its file is not on the server's disk, the video is not there for this account
 * (any more), or something else (the network). A
 * media element says only that it failed, and Chrome reports a 404 on a plain
 * <video src> as MEDIA_ERR_SRC_NOT_SUPPORTED too, so the server is asked.
 */
async function originalFailure(
  error: MediaError | null,
  url: string
): Promise<"format" | "file-missing" | "gone" | "other"> {
  if (error?.code === MediaError.MEDIA_ERR_DECODE) return "format";
  try {
    const res = await fetch(url, { headers: { Range: "bytes=0-0" } });
    if (res.ok) {
      void res.body?.cancel();
      return error?.code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED
        ? "format"
        : "other";
    }
    const { code } = (await res.json()) as { code?: string };
    if (code === "video_file_missing") return "file-missing";
    return res.status === 404 ? "gone" : "other";
  } catch {
    // No answer, or not Horde's.
    return "other";
  }
}

export function useLibraryRendition(
  video: Video | null,
  mode: DownloadVideoCodec,
  onCompatReady: (video: Video) => void,
  /** The video cannot play because its file is not on the server's disk. */
  onFileMissing: (video: Video) => void
): LibraryRenditionState {
  const limited = useAuth().user?.allowed_channels != null;
  const [support, setSupport] = useState<OriginalSupport>("unknown");
  /** The file `support` is about; another one is still being checked. */
  const [checkedFile, setCheckedFile] = useState<string | null>(null);
  const [forced, setForced] = useState(false);
  const [originalFailed, setOriginalFailed] = useState(false);
  const [compat, setCompat] = useState<CompatState | null>(null);
  const autoRequested = useRef<number | null>(null);
  const readyRef = useRef(onCompatReady);
  readyRef.current = onCompatReady;

  const videoId = video?.id ?? null;
  const offline = videoId != null && videoId < 0;
  // Compared while rendering, not reset in an effect: one render with the last
  // video's answers would load the new file, drop it and load it again.
  const file = video
    ? `${video.id}|${video.codec_string}|${video.file_path}`
    : null;
  const checking = video != null && !offline && checkedFile !== file;
  const videoIdRef = useRef(videoId);
  videoIdRef.current = videoId;

  useEffect(() => {
    setForced(false);
    setOriginalFailed(false);
    setCompat(video?.compat ?? null);
    if (!video || offline) {
      setSupport("unknown");
      return;
    }
    let cancelled = false;
    checkOriginalSupport(video).then((s) => {
      if (cancelled) return;
      setSupport(s);
      setCheckedFile(file);
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-check per file
  }, [file]);

  const effectiveSupport: OriginalSupport = originalFailed
    ? "unsupported"
    : support;
  const choice = video
    ? chooseRendition(effectiveSupport, video, { forceOriginal: forced })
    : { rendition: null };
  const blocked = !checking && video != null && choice.rendition === null;

  // WebKit cannot play some stored originals (Opus audio, late moov). The server
  // rewrites them on request only (never as a side effect of GET /stream), so ask
  // first and wait; if the request fails, fall through and try to play anyway.
  const [safariPrep, setSafariPrep] = useState<CompatState | null>(null);
  const [safariFailed, setSafariFailed] = useState(false);
  const safariRetries = useRef(0);
  const wantsSafariPrep =
    !checking &&
    videoId != null &&
    !offline &&
    choice.rendition === "original" &&
    isAppleWebkit();
  const safariPreparing =
    wantsSafariPrep && !safariFailed && safariPrep?.status !== "ready";

  useEffect(() => {
    setSafariPrep(null);
    setSafariFailed(false);
    safariRetries.current = 0;
  }, [videoId, video?.file_path]);

  useEffect(() => {
    if (!wantsSafariPrep || videoId == null || safariPrep != null) return;
    let cancelled = false;
    api
      .requestSafariPrep(videoId)
      .then((state) => {
        if (cancelled) return;
        setSafariPrep(state);
        if (state.status === "none" || state.status === "error") {
          setSafariFailed(true);
        }
      })
      .catch(() => {
        if (!cancelled) setSafariFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [wantsSafariPrep, videoId, safariPrep]);

  // An already-prepared file answers "ready" at once: only a real rewrite
  // shows the "Preparing for Safari" gate.
  const safariPending =
    safariPrep?.status === "queued" || safariPrep?.status === "running";
  useEffect(() => {
    if (!safariPending || videoId == null) return;
    const timer = window.setInterval(() => {
      api
        .getSafariPrep(videoId)
        .then((state) => {
          const step = nextSafariPrepStep(state.status, safariRetries.current);
          if (step === "retry") {
            // Re-issue the request: clearing the state lets the request effect run.
            safariRetries.current += 1;
            setSafariPrep(null);
            return;
          }
          setSafariPrep(state);
          if (step === "fail") setSafariFailed(true);
          if (step === "ready") {
            api
              .getVideo(videoId)
              .then((v) => readyRef.current(v))
              .catch(() => undefined);
          }
        })
        .catch(() => setSafariFailed(true));
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [safariPending, videoId]);

  const requestCompat = useCallback(() => {
    if (videoId == null || offline) return;
    api
      .requestCompat(videoId)
      .then(setCompat)
      .catch((err: unknown) =>
        setCompat({
          kind: "compat",
          status: "error",
          stage: null,
          progress: 0,
          error:
            err instanceof Error
              ? err.message
              : "Could not start the conversion",
        })
      );
  }, [videoId, offline]);

  // Sidecar mode promises "it just plays": start the copy without asking.
  useEffect(() => {
    if (!blocked || mode !== "sidecar" || videoId == null) return;
    if (autoRequested.current === videoId) return;
    const status = compat?.status ?? "none";
    if (status === "none") {
      autoRequested.current = videoId;
      requestCompat();
    }
  }, [blocked, mode, videoId, compat?.status, requestCompat]);

  // Poll while a job is pending; swap to the sidecar when it lands.
  const pending = compat?.status === "queued" || compat?.status === "running";
  useEffect(() => {
    if (!pending || videoId == null) return;
    const timer = window.setInterval(() => {
      api
        .getCompat(videoId)
        .then((state) => {
          setCompat(state);
          if (state.status === "ready") {
            api
              .getVideo(videoId)
              .then((v) => readyRef.current(v))
              .catch(() => undefined);
          }
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [pending, videoId]);

  const handleOriginalError = useCallback(
    async (error: MediaError | null): Promise<boolean | string> => {
      if (!video || offline) return false;
      const failure = await originalFailure(error, streamUrl(video.id));
      // Another video opened while checking: nothing to show for this one.
      if (videoIdRef.current !== video.id) return true;
      if (failure === "file-missing") {
        onFileMissing(video);
        return true;
      }
      if (failure === "gone")
        return limited
          ? "This channel is not one you can watch"
          : "This video is no longer in the library";
      if (choice.rendition !== "original") return false;
      // Every device plays H.264: it failing is a real error.
      if (video.vcodec === "h264" && (video.bit_depth ?? 8) <= 8) return false;
      if (failure !== "format") return false;
      setForced(false);
      setOriginalFailed(true);
      return true;
    },
    [video, offline, choice.rendition, onFileMissing, limited]
  );

  return {
    rendition: checking || safariPreparing ? null : choice.rendition,
    safariPreparing,
    safariRewriting: safariPreparing && safariPending,
    safariPrep,
    checking,
    support: effectiveSupport,
    compat,
    originalFailed,
    requestCompat,
    forceOriginal: () => setForced(true),
    handleOriginalError,
  };
}
