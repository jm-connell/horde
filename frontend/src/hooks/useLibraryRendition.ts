import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamUrl, type Rendition } from "../api";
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
  handleOriginalError: (error: MediaError | null) => Promise<boolean>;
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
 * Whether a failed original is the device's fault (it cannot decode or read the
 * format) rather than a missing file or the network. Chrome also reports a 404
 * on a plain <video src> as MEDIA_ERR_SRC_NOT_SUPPORTED, so that code only
 * counts when the server actually serves the file.
 */
export async function isFormatFailure(
  error: MediaError | null,
  url: string
): Promise<boolean> {
  if (error?.code === MediaError.MEDIA_ERR_DECODE) return true;
  if (error?.code !== MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED) return false;
  try {
    const res = await fetch(url, { headers: { Range: "bytes=0-0" } });
    void res.body?.cancel();
    return res.ok;
  } catch {
    return false;
  }
}

export function useLibraryRendition(
  video: Video | null,
  mode: DownloadVideoCodec,
  onCompatReady: (video: Video) => void
): LibraryRenditionState {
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
    async (error: MediaError | null): Promise<boolean> => {
      if (!video || offline) return false;
      if (choice.rendition !== "original") return false;
      // H.264 originals failing is a real error (missing file, network).
      if (video.vcodec === "h264" && (video.bit_depth ?? 8) <= 8) return false;
      if (!(await isFormatFailure(error, streamUrl(video.id)))) return false;
      // Another video opened while checking: nothing to show for this one.
      if (videoIdRef.current !== video.id) return true;
      setForced(false);
      setOriginalFailed(true);
      return true;
    },
    [video, offline, choice.rendition]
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
