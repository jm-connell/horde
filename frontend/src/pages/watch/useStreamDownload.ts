import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { queryKeys } from "../../queries/keys";
import { videoDetailQuery } from "../../queries/videos";
import { isActiveJob, useDownloads } from "../../context/DownloadContext";
import { usePlaybackActions } from "../../context/PlaybackContext";
import { useAuth } from "../../context/AuthContext";
import { useConfirm } from "../../context/ConfirmContext";
import { useToast } from "../../context/ToastContext";
import { useSettings } from "../../hooks/useSettings";
import { defaultPresetFor, orderedPresets } from "../../presets";
import { downloadProgressPercent } from "../../utils";
import { sameVideo } from "../../utils/sameVideo";
import { isLongStream, longStreamConfirm } from "../../utils/longStream";
import { setWatchResume } from "../../utils/watchHandoff";
import type { DownloadDestination } from "../../types";
import type { WatchSource } from "./useWatchVideo";

const STAY_DOWNLOAD_TOAST =
  "Downloading - Video will switch to full quality when ready";

/**
 * Downloading the stream being previewed: quality choices, the queued job and
 * its progress, and the switch to the library copy when the job completes.
 */
export function useStreamDownload({
  source,
  setSource,
  streamUrlParam,
  libraryValid,
  channelParam,
  streamStarted,
}: {
  source: WatchSource | null;
  setSource: (source: WatchSource | null) => void;
  streamUrlParam: string;
  libraryValid: boolean;
  channelParam: string;
  /** The stream has started (`useStreamStarted`): its sizes may be asked for. */
  streamStarted: boolean;
}) {
  const navigate = useNavigate();
  const [settings] = useSettings();
  const { can } = useAuth();
  const defaultPreset = settings.defaultDownloadPreset;
  // Read by the reset below, which runs per stream: a default changed in
  // another tab must not throw away a quality picked here.
  const defaultPresetRef = useRef(defaultPreset);
  defaultPresetRef.current = defaultPreset;
  const queryClient = useQueryClient();
  const { showToast, showError } = useToast();
  const confirm = useConfirm();
  const { onJobCompleted, submitDownload, progress, jobs } = useDownloads();
  const { playVideo, getStreamPosition } = usePlaybackActions();

  // Stream download controls
  const streamUrl = source?.kind === "stream" ? source.url : null;
  // With its stream: the page goes from one to another without a new start,
  // and a download of the last one is not this one's.
  const [activeOf, setActiveOf] = useState<{ url: string; id: number } | null>(
    null
  );
  const activeJobId = activeOf?.url === streamUrl ? activeOf.id : null;
  const [selectedPreset, setSelectedPreset] = useState(defaultPreset);
  const [availablePresets, setAvailablePresets] = useState<string[]>([]);
  const [presetSizes, setPresetSizes] = useState<Record<string, number>>({});
  const swapPendingRef = useRef(false);
  const userPickedPresetRef = useRef(false);
  const activeJobIdRef = useRef<number | null>(null);
  activeJobIdRef.current = activeJobId;

  useEffect(() => {
    if (libraryValid || !streamUrlParam) return;
    setSelectedPreset(defaultPresetRef.current);
    setAvailablePresets([]);
    setPresetSizes({});
    userPickedPresetRef.current = false;
  }, [streamUrlParam, libraryValid]);

  // Resolve download presets for stream
  const streamSource = source?.kind === "stream" ? source : null;
  const streamPreview = useQuery({
    queryKey: queryKeys.preview.download(streamSource?.url ?? ""),
    queryFn: ({ signal }) =>
      api.previewDownload(streamSource?.url ?? "", { signal }),
    // The qualities come with the stream's details; this adds their sizes.
    enabled: !!streamSource && streamStarted && can("download"),
  });
  const streamMetaPresets = streamSource?.meta.available_presets;
  const streamPreviewData = streamPreview.data;
  useEffect(() => {
    const applyPresets = (presetsList: string[]) => {
      if (presetsList.length === 0) return;
      const ordered = orderedPresets(presetsList);
      if (ordered.length === 0) return;
      setAvailablePresets(ordered);
      // A queued job keeps its own quality: leave the selection matching it.
      if (!userPickedPresetRef.current && activeJobIdRef.current == null) {
        setSelectedPreset(defaultPresetFor(defaultPreset, ordered));
      }
    };
    if (streamMetaPresets?.length) applyPresets(streamMetaPresets);
    const p = streamPreviewData;
    if (!p || p.is_playlist) return;
    if (p.available_presets?.length) applyPresets(p.available_presets);
    if (p.preset_sizes && Object.keys(p.preset_sizes).length > 0) {
      setPresetSizes(p.preset_sizes);
    }
  }, [streamMetaPresets, streamPreviewData, defaultPreset]);

  // Resume in-flight download for this stream URL
  useEffect(() => {
    if (source?.kind !== "stream" || activeJobId != null) return;
    const existing = jobs.find(
      (j) =>
        sameVideo(j.url, source.url) &&
        j.destination !== "device" &&
        isActiveJob(j, progress[j.id])
    );
    if (existing) setActiveOf({ url: source.url, id: existing.id });
  }, [source, jobs, progress, activeJobId]);

  // Download complete → handoff to library watch
  useEffect(() => {
    return onJobCompleted((completedId) => {
      if (source?.kind !== "stream") return;
      const jobId = activeJobIdRef.current;
      if (jobId == null || completedId == null) return;
      if (swapPendingRef.current) return;

      void (async () => {
        try {
          const job = await api.getJob(jobId);
          if (job.status !== "completed" || job.video_id !== completedId) {
            return;
          }
          swapPendingRef.current = true;
          setActiveOf(null);

          const sec = getStreamPosition();
          if (sec >= 5) {
            await api.saveProgress(completedId, sec).catch(() => undefined);
          }
          const video = await queryClient.fetchQuery({
            ...videoDetailQuery(completedId),
            staleTime: 0,
          });
          const resumeAt = sec > 1 ? sec : video.last_position_sec;
          setWatchResume(completedId, resumeAt);
          const handedOff = {
            ...video,
            last_position_sec: resumeAt,
          };
          setSource({ kind: "library", video: handedOff });
          playVideo(handedOff);
          showToast("Download complete — switching to full quality");
          navigate(`/watch/${completedId}`, {
            state: { resumeAt },
          });
        } catch {
          showError("Download finished, but could not open the video");
          swapPendingRef.current = false;
        }
      })();
    });
  }, [
    onJobCompleted,
    source,
    setSource,
    getStreamPosition,
    playVideo,
    navigate,
    showToast,
    showError,
    queryClient,
  ]);

  useEffect(() => {
    if (activeJobId == null) return;
    const live = progress[activeJobId];
    if (!live) return;
    if (live.status === "error") {
      showError(live.error || "Download failed");
      setActiveOf(null);
      swapPendingRef.current = false;
    } else if (live.status === "cancelled") {
      setActiveOf(null);
      swapPendingRef.current = false;
    }
  }, [activeJobId, progress, showToast, showError]);

  const live = activeJobId != null ? progress[activeJobId] : undefined;
  const activeJob =
    activeJobId != null
      ? (jobs.find((j) => j.id === activeJobId) ?? null)
      : null;
  const downloadPercent = downloadProgressPercent(
    live?.progress ?? activeJob?.progress,
    live?.downloaded_bytes,
    live?.total_bytes
  );
  const downloadActive = activeJob != null && isActiveJob(activeJob, live);

  /** A very long stream is asked about first; false when the answer is no. */
  async function confirmLength(): Promise<boolean> {
    if (source?.kind !== "stream") return false;
    const { was_live: wasLive, duration } = source.meta;
    return (
      !isLongStream(Boolean(wasLive), duration) ||
      (await confirm(
        longStreamConfirm(duration ?? 0, presetSizes[selectedPreset])
      ))
    );
  }

  /** Queue the download; settles once the server has it (or refused). */
  async function start(destination: DownloadDestination) {
    if (source?.kind !== "stream") return;
    try {
      const job = await submitDownload(source.url, selectedPreset, {
        title: source.meta.title ?? undefined,
        channel: source.meta.channel ?? (channelParam || undefined),
        destination,
      });
      if (destination === "device") return;
      setActiveOf({ url: source.url, id: job.id });
      swapPendingRef.current = false;
      showToast(STAY_DOWNLOAD_TOAST);
    } catch (err: unknown) {
      showToast(
        err instanceof Error ? err.message : "Could not start download"
      );
    }
  }

  const pickPreset = (preset: string) => {
    userPickedPresetRef.current = true;
    setSelectedPreset(preset);
  };

  return {
    selectedPreset,
    pickPreset,
    /** Best first; the default alone until the stream's own are known. */
    presets: availablePresets.length > 0 ? availablePresets : [defaultPreset],
    presetSizes,
    /** Of the stream's best picture, when known. */
    sourceHeight: streamSource?.meta.preview_height ?? null,
    live,
    activeJob: downloadActive ? activeJob : null,
    downloadPercent,
    confirmLength,
    start,
  };
}

export type StreamDownload = ReturnType<typeof useStreamDownload>;
