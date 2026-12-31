import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { isNetworkFailure } from "../../api/client";
import { canRetryLookup } from "../../downloadErrors";
import { preloadDashPlayer } from "../../hooks/useShakaDash";
import { queryKeys } from "../../queries/keys";
import { WARM_REPEAT_MS } from "../../queries/streamWarmup";
import { replaceVideoInLists, videoDetailQuery } from "../../queries/videos";
import { usePlaybackActions } from "../../context/PlaybackContext";
import type { StreamPreviewMeta, Video } from "../../types";
import { parseChapters } from "../../utils";
import { clearWatchResume, peekWatchResume } from "../../utils/watchHandoff";

export type WatchSource =
  | { kind: "library"; video: Video }
  | { kind: "stream"; url: string; meta: StreamPreviewMeta };

const NOT_SAVED_HERE =
  "You’re offline, and this video isn’t saved on this device.";

/**
 * Loads what the watch page shows: a library video (kept current while the
 * server is still processing it) or the metadata of a not-yet-downloaded
 * stream, and hands it to the player.
 */
export function useWatchVideo({
  libraryId,
  libraryValid,
  streamUrlParam,
  channelParam,
  startParam = null,
}: {
  libraryId: number;
  libraryValid: boolean;
  streamUrlParam: string;
  channelParam: string;
  /** `?t=`: start here instead of the saved position. */
  startParam?: number | null;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const {
    playVideo,
    playStream,
    close,
    suspendPlaybackMedia,
    updateCurrentVideo,
    streamBeganLive,
    forgetStreamBeganLive,
  } = usePlaybackActions();
  const [source, setSource] = useState<WatchSource | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** The failure may pass: offer to read the stream again. */
  const [canRetry, setCanRetry] = useState(false);
  const [loading, setLoading] = useState(true);

  // --- Load library video ---
  const libraryQuery = useQuery({
    ...videoDetailQuery(libraryId),
    // Negative ids are offline-only device downloads (see offline/manager).
    enabled: libraryValid,
    // Keep this page's copy current while the server is still working on it
    // (subtitles, summary, sprites, chapters). One that could not be loaded
    // without a connection loads by itself once there is one.
    refetchInterval: (query) => {
      const v = query.state.data;
      if (!v) return isNetworkFailure(query.state.error) ? 3000 : false;
      return v.subtitles_pending ||
        v.processing_summary ||
        v.processing_sprites ||
        v.processing_chapters
        ? 3000
        : false;
    },
  });
  const handedOffRef = useRef<number | null>(null);
  /** The `?t=` already handed to the player (a different one seeks). */
  const appliedStartRef = useRef<number | null>(null);
  // Read by the load effects without restarting them: a new `t` only seeks.
  const startRef = useRef(startParam);
  startRef.current = startParam;

  useEffect(() => {
    if (!libraryValid) return;
    handedOffRef.current = null;
    suspendPlaybackMedia({ videoId: libraryId });
    setLoading(true);
    setError(null);
  }, [libraryId, libraryValid, suspendPlaybackMedia]);

  useEffect(() => {
    if (!libraryValid) return;
    // A failed refresh of a video that is already playing must not replace it.
    if (libraryQuery.isLoadingError) {
      setError(
        isNetworkFailure(libraryQuery.error)
          ? NOT_SAVED_HERE
          : "Video not found"
      );
      setLoading(false);
      return;
    }
    const v = libraryQuery.data;
    if (!v) return;
    if (handedOffRef.current === libraryId) {
      // A later refresh of the same video: update, do not restart playback.
      setSource({ kind: "library", video: v });
      updateCurrentVideo(v);
      return;
    }
    handedOffRef.current = libraryId;
    const fromHandoff = peekWatchResume(libraryId);
    const navResume = (location.state as { resumeAt?: number } | null)
      ?.resumeAt;
    const resumeAt =
      fromHandoff ??
      (typeof navResume === "number" && navResume > 1 ? navResume : null);
    const merged =
      startParam != null
        ? { ...v, last_position_sec: startParam }
        : resumeAt != null && resumeAt > 1
          ? { ...v, last_position_sec: resumeAt }
          : v;
    appliedStartRef.current = startParam;
    clearWatchResume(libraryId);
    setSource({ kind: "library", video: merged });
    // Restored without its file: nothing to play (the page says so), and what
    // played before stops, as it would for any other video opened here.
    if (v.status === "missing") close();
    else playVideo(merged, { savedSec: v.last_position_sec });
    setError(null);
    setLoading(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional handoff once per video; the resume position comes from the navigation state at that moment
  }, [libraryQuery.data, libraryQuery.isLoadingError, libraryId, libraryValid]);

  // A new `?t=` for the video that is already playing seeks instead of reloading.
  useEffect(() => {
    if (startParam == null || appliedStartRef.current === startParam) return;
    if (!source) return;
    appliedStartRef.current = startParam;
    window.dispatchEvent(
      new CustomEvent("horde:seek", { detail: { sec: startParam } })
    );
  }, [startParam, source]);

  // --- Load stream meta ---
  const streamMode = !libraryValid && !!streamUrlParam;
  const metaQuery = useQuery({
    queryKey: queryKeys.preview.meta(streamUrlParam),
    queryFn: ({ signal }) => api.getPreviewMeta(streamUrlParam, { signal }),
    enabled: streamMode,
    // Details a hover warm-up just loaded are used as they are: a refetch on
    // mount would hand the player the stream a second time.
    staleTime: WARM_REPEAT_MS,
  });
  useEffect(() => {
    if (streamMode) preloadDashPlayer();
  }, [streamMode]);
  // Leaving marks them stale, so the next visit asks again (resume point).
  useEffect(() => {
    if (!streamMode) return;
    return () => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.preview.meta(streamUrlParam),
        exact: true,
        refetchType: "none",
      });
    };
  }, [streamMode, streamUrlParam, queryClient]);

  useEffect(() => {
    if (libraryValid) return;
    if (!streamUrlParam) {
      setError("There is no video at this address.");
      setLoading(false);
      return;
    }
    suspendPlaybackMedia({ streamUrl: streamUrlParam });
    setLoading(true);
    setError(null);
    setSource(null);
  }, [streamUrlParam, libraryValid, suspendPlaybackMedia]);

  const { refetch: readMeta } = metaQuery;
  const retry = () => {
    setLoading(true);
    setError(null);
    void readMeta();
  };

  // A stream opened from a link and found finished is a watch of its
  // recording, also while the player still holds the live broadcast it was
  // (left in the mini player): that playback is over. Expanding the mini
  // player, Back and a reload go on with it instead. Judged once per visit,
  // on details read for it (a copy cached while it was live says nothing).
  const navigationType = useNavigationType();
  const samePlayback = Boolean(
    (location.state as { samePlayback?: boolean } | null)?.samePlayback
  );
  const openedMeta =
    metaQuery.isFetchedAfterMount || !metaQuery.isStale ? metaQuery.data : null;
  const judgedVisitRef = useRef<string | null>(null);
  useEffect(() => {
    if (!streamMode || !openedMeta) return;
    if (judgedVisitRef.current === location.key) return;
    judgedVisitRef.current = location.key;
    if (navigationType === "PUSH" && !samePlayback && !openedMeta.is_live) {
      forgetStreamBeganLive(streamUrlParam);
    }
  }, [
    streamMode,
    openedMeta,
    location.key,
    navigationType,
    samePlayback,
    streamUrlParam,
    forgetStreamBeganLive,
  ]);

  useEffect(() => {
    if (!streamMode) return;
    if (metaQuery.isLoadingError) {
      const err = metaQuery.error;
      setError(err instanceof Error ? err.message : "Could not load stream");
      setCanRetry(canRetryLookup(err));
      setLoading(false);
      return;
    }
    const meta = metaQuery.data;
    if (!meta) return;
    // A broadcast watched live that has since been downloaded goes on as the
    // stream it is: moving to the library copy would start that playing, and
    // count as a watch of it.
    if (meta.library_video_id != null && !streamBeganLive(streamUrlParam)) {
      const t = startRef.current;
      const start = t != null ? `?t=${t}` : "";
      navigate(`/watch/${meta.library_video_id}${start}`, { replace: true });
      return;
    }
    appliedStartRef.current = startRef.current;
    setSource({ kind: "stream", url: streamUrlParam, meta });
    setLoading(false);
  }, [
    streamMode,
    metaQuery.data,
    metaQuery.isLoadingError,
    metaQuery.error,
    streamUrlParam,
    navigate,
    streamBeganLive,
  ]);

  // Start stream playback
  /** Where the account left this stream, read once as it opens. */
  const streamResumeRef = useRef<{ url: string; sec: number | null } | null>(
    null
  );
  useEffect(() => {
    if (source?.kind !== "stream") return;
    if (streamResumeRef.current?.url !== source.url) {
      // A later refresh of the details must not move the start position.
      const left = source.meta.is_live ? 0 : source.meta.resume_sec;
      streamResumeRef.current = {
        url: source.url,
        sec: left > 1 ? left : null,
      };
    }
    playStream({
      url: source.url,
      title: source.meta.title || "Untitled",
      channel: source.meta.channel ?? null,
      poster: source.meta.thumbnail_url ?? null,
      chapters: source.meta.is_live
        ? []
        : parseChapters(source.meta.description),
      sourceUrl: source.meta.source_url,
      channelParam: channelParam || source.meta.channel,
      subtitles: source.meta.is_live ? [] : (source.meta.subtitles ?? []),
      liveVideoId: source.meta.is_live ? (source.meta.id ?? null) : null,
      storyboard: source.meta.storyboard ?? null,
      durationSec: source.meta.duration ?? null,
      channelUrl: source.meta.channel_url ?? null,
      startSec: appliedStartRef.current ?? streamResumeRef.current.sec,
    });
  }, [source, channelParam, playStream]);

  /** Show an edited copy of the library video here, in the player and in the lists. */
  const setVideo = useCallback(
    (v: Video) => {
      setSource({ kind: "library", video: v });
      updateCurrentVideo(v);
      // The library lists and this page's copy show the edit too.
      queryClient.setQueryData(queryKeys.videos.detail(v.id), v);
      replaceVideoInLists(queryClient, v);
    },
    [updateCurrentVideo, queryClient]
  );

  return {
    source,
    setSource,
    loading,
    error,
    /** `error` is that there is no connection: what is saved here still plays. */
    offline: error === NOT_SAVED_HERE,
    retry: streamMode && canRetry ? retry : null,
    setVideo,
  };
}
