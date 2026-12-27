import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { describeError } from "../../apiErrors";
import { usePresets } from "../../queries/app";
import {
  deleteErrorMessage,
  useAfterDelete,
  useTrashRetentionDays,
} from "../../queries/trash";
import { videoDetailQuery } from "../../queries/videos";
import { deleteConfirmCopy } from "../../trash";
import { useConfirm } from "../../context/ConfirmContext";
import { useDownloads } from "../../context/DownloadContext";
import { usePlaybackActions } from "../../context/PlaybackContext";
import { useToast } from "../../context/ToastContext";
import { presetForHeight } from "../../presets";
import { useSettings } from "../../hooks/useSettings";
import type { Video } from "../../types";
import type { WatchSource } from "./useWatchVideo";

/**
 * What can be done to the library video on screen: edit, change its
 * resolution (redownload), normalize its volume and delete it. The redownload
 * handoff to the new file also lives here.
 */
export function useWatchActions({
  video,
  setSource,
}: {
  video: Video | null;
  setSource: (source: WatchSource | null) => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const { showToast, showError } = useToast();
  const { onJobCompleted, refreshJobs } = useDownloads();
  const { playVideo, getCurrentPosition } = usePlaybackActions();
  const presets = usePresets();
  const [settings] = useSettings();
  const retentionDays = useTrashRetentionDays();
  const afterDelete = useAfterDelete();
  const [editing, setEditing] = useState(false);
  const [editFocus, setEditFocus] = useState<"notes" | undefined>(undefined);
  const redownloadPending = useRef(false);

  useEffect(() => {
    return onJobCompleted((completedId, event) => {
      if (!redownloadPending.current || !video || completedId !== video.id)
        return;
      redownloadPending.current = false;

      void (async () => {
        try {
          const sec = getCurrentPosition();
          if (sec >= 5) {
            await api.saveProgress(video.id, sec).catch(() => undefined);
          }
          const updated = await queryClient.fetchQuery({
            ...videoDetailQuery(video.id),
            staleTime: 0,
          });
          const resumeAt = sec > 1 ? sec : updated.last_position_sec;
          const merged = { ...updated, last_position_sec: resumeAt };
          setSource({ kind: "library", video: merged });
          playVideo(merged);
          if (event?.quality_warning) {
            showToast(event.quality_warning);
          } else {
            showToast("Redownload complete — switching to new quality");
          }
        } catch {
          queryClient
            .fetchQuery({ ...videoDetailQuery(video.id), staleTime: 0 })
            .then((v) => setSource({ kind: "library", video: v }))
            .catch(() => undefined);
          showToast(event?.quality_warning || "Redownload complete.");
        }
      })();
    });
  }, [
    onJobCompleted,
    video,
    setSource,
    showToast,
    getCurrentPosition,
    playVideo,
    queryClient,
  ]);

  const redownloadMutation = useMutation({
    mutationFn: (v: {
      id: number;
      preset: string;
      normalize: boolean;
      message: string;
    }) =>
      api.redownloadVideo(
        v.id,
        v.preset,
        v.normalize,
        settings.downloadVideoCodec
      ),
    onMutate: () => {
      redownloadPending.current = true;
    },
    onSuccess: async (_video, v) => {
      showToast(v.message);
      // Still pending until the job is listed, so it cannot be queued twice.
      await refreshJobs();
    },
    onError: (err) => {
      redownloadPending.current = false;
      showError(describeError(err) || "Could not start download");
    },
  });
  const redownloading = redownloadMutation.isPending;

  const deleteMutation = useMutation({
    mutationFn: (v: { id: number; title: string }) =>
      api.deleteVideo(v.id, true),
    onSuccess: (result, v) => {
      afterDelete(
        result.trashEntryIds,
        result.trashEntryIds.length
          ? `Moved “${v.title}” to the trash`
          : `Deleted “${v.title}”`
      );
      navigate("/");
    },
    onError: (err) => showError(deleteErrorMessage(err)),
  });

  /** Replace the file with one at another quality; settles once it is queued. */
  const onRedownload = async (preset: string) => {
    if (!video) return;
    await redownloadMutation
      .mutateAsync({
        id: video.id,
        preset,
        normalize: settings.normalizeVolumeOnDownload,
        message: "Downloading — the video switches over when it is ready",
      })
      .catch(() => undefined); // onError has said so
  };

  /** The preset of the video's height, from those offered. */
  const presetForCurrentHeight = (v: Video): string => {
    const h = v.height_px;
    let preset = h && h > 0 ? presetForHeight(h) : "best";
    if (!presets.includes(preset)) {
      preset = presets.includes("1080p") ? "1080p" : (presets[0] ?? "best");
    }
    return preset;
  };

  /** A video restored without its file: download it into the same entry. */
  const onDownloadAgain = () => {
    if (!video) return;
    redownloadMutation.mutate({
      id: video.id,
      preset: presetForCurrentHeight(video),
      normalize: settings.normalizeVolumeOnDownload,
      message: "Downloading it again — check the Download page for progress.",
    });
  };

  const onNormalizeVolume = () => {
    if (!video) return;
    redownloadMutation.mutate({
      id: video.id,
      preset: presetForCurrentHeight(video),
      normalize: true,
      message:
        "Normalizing via redownload — check the Download page for progress.",
    });
  };

  const onDelete = async () => {
    if (!video) return;
    const copy = deleteConfirmCopy(retentionDays, {
      count: 1,
      title: video.title,
    });
    const ok = await confirm({
      title: copy.title,
      body: copy.body,
      confirmLabel: copy.confirmLabel,
      danger: true,
    });
    if (!ok) return;
    deleteMutation.mutate({ id: video.id, title: video.title });
  };

  return {
    editing,
    setEditing,
    editFocus,
    setEditFocus,
    presets,
    currentPreset: video ? presetForCurrentHeight(video) : "best",
    redownloading,
    onRedownload,
    onDownloadAgain,
    onNormalizeVolume,
    onDelete,
  };
}

export type WatchActionsState = ReturnType<typeof useWatchActions>;
