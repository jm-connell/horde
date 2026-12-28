import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../../api";
import { describeError } from "../../apiErrors";
import type { AiTarget } from "../../components/aiTarget";
import type { AskVideo } from "../../components/helpChat";
import { useAuth } from "../../context/AuthContext";
import { extractYouTubeId } from "../../hooks/useSponsorBlock";
import { usePlaybackActions } from "../../context/PlaybackContext";
import { useToast } from "../../context/ToastContext";
import { appSettingsQuery } from "../../queries/app";
import { queryKeys } from "../../queries/keys";
import { useStreamAi } from "../../queries/preview";
import { useAiStatus } from "../../queries/status";
import type { AiChaptersMode, StreamAi, Video } from "../../types";
import { chaptersFromApi, formatDate, parseChapters } from "../../utils";
import type { WatchSource } from "./useWatchVideo";

/**
 * Waits before each further try while a stream's captions have not loaded.
 * Spaced out: YouTube's caption endpoint rate-limits, and asking again at
 * once keeps it limited.
 */
const CAPTION_RETRY_DELAYS_MS = [3000, 6000, 12_000, 20_000];

function abortableDelay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      window.clearTimeout(id);
      reject(new DOMException("Aborted", "AbortError"));
    };
    const id = window.setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", abort, { once: true });
  });
}

/**
 * Run a stream AI request, waiting while its captions load. The server
 * answers `captions_unavailable` when the caption fetch failed for a passing
 * reason (YouTube was slow or busy) and fetches them again on the next try,
 * so that is a reason to wait, and an error only once it keeps happening.
 */
async function whileCaptionsLoad<T>(
  run: () => Promise<T>,
  signal?: AbortSignal
): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await run();
    } catch (err) {
      const waiting =
        err instanceof ApiError && err.code === "captions_unavailable";
      if (!waiting || attempt >= CAPTION_RETRY_DELAYS_MS.length) throw err;
      await abortableDelay(CAPTION_RETRY_DELAYS_MS[attempt], signal);
    }
  }
}

/**
 * Which AI features this install offers for the video on screen (summary,
 * chat, chapters), generating its chapters on demand, and the `AiTarget` the
 * AI panel works on. A streamed video keeps its results on the server for a
 * while (`/api/preview/ai`); they move onto the library video on download.
 */
export function useWatchAi(
  source: WatchSource | null,
  setVideo: (video: Video) => void
) {
  const { showError } = useToast();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const { setStreamChapters } = usePlaybackActions();
  const [chapterError, setChapterError] = useState<string | null>(null);
  const video = source?.kind === "library" ? source.video : null;
  const stream = source?.kind === "stream" ? source : null;
  const videoId = video?.id;
  const streamUrl = stream?.url ?? "";
  const isLibrary = video != null;
  const isStream = stream != null;
  const canUseAi = can("use_ai");

  // --- Which AI features this install offers ---
  const wantsFeatures = isLibrary || (isStream && canUseAi);
  const appSettings = useQuery({
    ...appSettingsQuery(),
    enabled: wantsFeatures,
  }).data;
  const aiStatus = useAiStatus({ enabled: wantsFeatures }).data;
  const streamAi = useStreamAi(streamUrl, isStream && canUseAi).data;
  const streamSupported = !!streamAi && streamAi.supported;
  const aiFeatures = useMemo(() => {
    if (!appSettings || !aiStatus) {
      return {
        summaries: false,
        chapters: false,
        chaptersMode: "on_download" as AiChaptersMode,
        chat: false,
      };
    }
    const ai = appSettings.ai;
    const llmConnected = !!aiStatus.enabled && !!aiStatus.reachable;
    return {
      summaries: llmConnected && !!ai.ai_summaries,
      chapters: llmConnected && !!ai.ai_chapters,
      chaptersMode: (ai.ai_chapters_mode === "on_watch"
        ? "on_watch"
        : "on_download") as AiChaptersMode,
      chat: llmConnected && !!ai.ai_chat,
    };
  }, [appSettings, aiStatus]);
  const aiSummariesEnabled = aiFeatures.summaries;
  const aiChaptersEnabled = aiFeatures.chapters;
  const aiChaptersMode = aiFeatures.chaptersMode;
  const aiChatEnabled = aiFeatures.chat;

  useEffect(() => {
    setChapterError(null);
  }, [videoId, streamUrl]);

  // The video on screen, read by mutation callbacks that finish later: the
  // page is not remounted between videos, so a late result must be checked.
  const targetRef = useRef({ videoId, streamUrl });
  useEffect(() => {
    targetRef.current = { videoId, streamUrl };
  });

  const chaptersMutation = useMutation({
    mutationFn: ({ id, force }: { id: number; force: boolean }) =>
      api.generateVideoChapters(id, { force }),
    onMutate: () => {
      setChapterError(null);
    },
    onSuccess: (updated) => {
      if (updated.id === targetRef.current.videoId) setVideo(updated);
    },
    onError: (err, { id }) => {
      if (id !== targetRef.current.videoId) return;
      const msg = describeError(err) || "Could not generate chapters";
      setChapterError(msg);
      showError(msg);
    },
  });
  const streamChaptersMutation = useMutation({
    mutationFn: ({
      url,
      force,
      signal,
    }: {
      url: string;
      force: boolean;
      signal?: AbortSignal;
    }) =>
      whileCaptionsLoad(
        () => api.generateStreamChapters(url, { force, signal }),
        signal
      ),
    onMutate: () => {
      setChapterError(null);
    },
    onSuccess: (res: StreamAi, { url }) => {
      queryClient.setQueryData(queryKeys.preview.ai(url), res);
    },
    onError: (err, { url }) => {
      // The server may have stored an empty caption track or created the row.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.preview.ai(url),
      });
      if (url !== targetRef.current.streamUrl) return;
      const msg = describeError(err) || "Could not generate chapters";
      setChapterError(msg);
      showError(msg);
    },
  });
  const generatingChapters =
    (chaptersMutation.isPending &&
      chaptersMutation.variables?.id === videoId) ||
    (streamChaptersMutation.isPending &&
      streamChaptersMutation.variables?.url === streamUrl);
  const generateChapters = useCallback(
    async (force: boolean) => {
      if (video) {
        await chaptersMutation
          .mutateAsync({ id: video.id, force })
          .catch(() => {
            // reported by the mutation's onError
          });
      } else if (streamUrl) {
        await streamChaptersMutation
          .mutateAsync({ url: streamUrl, force })
          .catch(() => {
            // reported by the mutation's onError
          });
      }
    },
    [video, streamUrl, chaptersMutation, streamChaptersMutation]
  );

  // A stream's chapters: the description's, else the AI ones saved for it.
  const streamDescription = stream?.meta.description;
  const descriptionChapters = useMemo(
    () => (streamDescription ? parseChapters(streamDescription) : []),
    [streamDescription]
  );
  const savedAiChapters = streamAi?.chapters;
  const aiStreamChapters = useMemo(
    () => chaptersFromApi(savedAiChapters),
    [savedAiChapters]
  );
  // A broadcast that is live has no chapters or captions yet (the player shows
  // its DVR window instead), so nothing chapter- or caption-based is offered.
  const isLive = !!stream?.meta.is_live;
  const streamChapters = useMemo(
    () =>
      isLive
        ? []
        : descriptionChapters.length > 0
          ? descriptionChapters
          : aiStreamChapters,
    [isLive, descriptionChapters, aiStreamChapters]
  );
  // Hand them to the player (chapter markers) too.
  useEffect(() => {
    if (streamUrl) setStreamChapters(streamUrl, streamChapters);
  }, [streamUrl, streamChapters, setStreamChapters]);

  const hasSubtitles = stream
    ? !isLive &&
      stream.meta.subtitles.length > 0 &&
      streamAi?.has_captions !== false
    : (video?.subtitles?.length ?? 0) > 0;
  const aiAvailable = isLibrary || (isStream && canUseAi && streamSupported);
  const canAiSummarize = aiAvailable && hasSubtitles && aiSummariesEnabled;
  const chaptersSource = video
    ? video.chapters_source
    : stream && !isLive
      ? descriptionChapters.length > 0
        ? ("description" as const)
        : aiStreamChapters.length > 0
          ? ("ai" as const)
          : null
      : null;
  const hasAiChapters = chaptersSource === "ai";
  const chapterBusy =
    generatingChapters || !!(video && video.processing_chapters);
  const canGenerateChapters =
    aiAvailable &&
    aiChaptersEnabled &&
    hasSubtitles &&
    (chaptersSource == null || chaptersSource === "ai");
  // Nothing generates a stream's chapters on its own, so the button is
  // always offered there; for a download it follows the "when" setting.
  const showChapterGenerate =
    canGenerateChapters &&
    !hasAiChapters &&
    (isStream ||
      aiChaptersMode === "on_watch" ||
      chapterBusy ||
      !!chapterError);
  const showChapterActions =
    canGenerateChapters && (hasAiChapters || showChapterGenerate);
  const mediaTitle = video ? video.title : stream?.meta.title;
  const mediaDescription = video ? video.description : stream?.meta.description;
  const canAiChat =
    aiAvailable &&
    // A video saved only to this device: the server cannot read it.
    !(videoId != null && videoId < 0) &&
    aiChatEnabled &&
    !!(
      (mediaTitle || "").trim() ||
      (mediaDescription || "").trim() ||
      hasSubtitles
    );
  const aiSummary = video ? video.ai_summary : streamAi?.summary;
  // A saved summary shows even when it cannot be generated again.
  const showAiSection = canAiSummarize || !!(aiSummary ?? "").trim();

  // --- The AI panel's view of the video ---
  // What Ask is told about this video (it answers from it on this page).
  const libraryYoutubeId = video?.source_url
    ? extractYouTubeId(video.source_url, "") || null
    : null;
  const streamYoutubeId = stream?.meta.id ?? null;
  const askVideo = useMemo<AskVideo | null>(
    () =>
      videoId != null
        ? {
            library_id: videoId,
            youtube_id: libraryYoutubeId,
            url: null,
            title: mediaTitle ?? "",
          }
        : streamUrl
          ? {
              library_id: null,
              youtube_id: streamYoutubeId,
              url: streamUrl,
              title: mediaTitle ?? "",
            }
          : null,
    [videoId, libraryYoutubeId, streamUrl, streamYoutubeId, mediaTitle]
  );
  const summarizeLibrary = useCallback(
    async (force: boolean, signal: AbortSignal) => {
      if (videoId == null) return;
      setVideo(await api.summarizeVideo(videoId, { force, signal }));
    },
    [videoId, setVideo]
  );
  const summarizeStream = useCallback(
    async (force: boolean, signal: AbortSignal) => {
      if (!streamUrl) return;
      try {
        const res = await whileCaptionsLoad(
          () => api.summarizeStream(streamUrl, { force, signal }),
          signal
        );
        queryClient.setQueryData(queryKeys.preview.ai(streamUrl), res);
      } catch (err) {
        // Refresh has_captions / expires_at, which a failed run may change.
        void queryClient.invalidateQueries({
          queryKey: queryKeys.preview.ai(streamUrl),
        });
        throw err;
      }
    },
    [streamUrl, queryClient]
  );
  const processingSummary = !!video?.processing_summary;
  const expiresAt = streamAi?.expires_at ?? null;
  const target = useMemo<AiTarget | null>(() => {
    if (videoId != null) {
      return {
        key: `video:${videoId}`,
        summary: aiSummary ?? null,
        processingSummary,
        summarize: summarizeLibrary,
      };
    }
    if (streamUrl) {
      const until = formatDate(expiresAt);
      return {
        key: `stream:${streamUrl}`,
        summary: aiSummary ?? null,
        processingSummary: false,
        generateOnExpand: true,
        note: until
          ? `Saved until ${until} \u2014 downloading the video keeps it.`
          : null,
        summarize: summarizeStream,
      };
    }
    return null;
  }, [
    videoId,
    streamUrl,
    aiSummary,
    processingSummary,
    expiresAt,
    summarizeLibrary,
    summarizeStream,
  ]);

  return {
    target,
    // Only when this account may chat about it (Ask ignores it otherwise).
    askVideo: canAiChat ? askVideo : null,
    streamChapters,
    canAiSummarize,
    showAiSection,
    chaptersSource,
    hasAiChapters,
    chapterBusy,
    chapterError,
    showChapterGenerate,
    showChapterActions,
    generateChapters,
  };
}

export type WatchAi = ReturnType<typeof useWatchAi>;
