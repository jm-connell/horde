import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, downloadFileUrl, triggerBrowserDownload } from "../../api";
import {
  deviceDetail,
  useDeviceCopy,
} from "../../components/download/devicePlace";
import type { DownloadPlace, PlaceId } from "../../components/download/places";
import { LibraryPlaceIcon } from "../../components/downloadIcons";
import { useAuth } from "../../context/AuthContext";
import { useConfirm } from "../../context/ConfirmContext";
import { isActiveJob, useDownloads } from "../../context/DownloadContext";
import { useToast } from "../../context/ToastContext";
import { useOfflineMode } from "../../offline/hooks";
import { offlineManager } from "../../offline/manager";
import { orderedPresets, presetForHeight, qualityLabel } from "../../presets";
import { queryKeys } from "../../queries/keys";
import type { Video } from "../../types";
import {
  downloadProcessingLabel,
  downloadProgressPercent,
  effectiveSourceUrl,
  formatSize,
} from "../../utils";
import { useLibraryDetail } from "../../components/download/useLibraryDetail";
import type { WatchActionsState } from "./useWatchActions";

/**
 * Where a library video can be downloaded: it is in the library already, so
 * that place offers another quality in its stead; the device gets a copy.
 */
export function useLibraryPlaces(
  video: Video,
  actions: WatchActionsState,
  /** The place on show, so its qualities are only looked up when wanted. */
  shown: PlaceId | null
): DownloadPlace[] {
  const { can } = useAuth();
  const confirm = useConfirm();
  const { showToast, showError } = useToast();
  const { jobs, progress, cancelJob } = useDownloads();
  const offline = useOfflineMode();
  const libraryDetail = useLibraryDetail();
  const device = useDeviceCopy(video.id);
  const [picked, setPicked] = useState<string | null>(null);
  // Replaced: the new file's quality is the one to start from again.
  useEffect(() => setPicked(null), [video.id, video.file_path]);

  const sourceUrl = effectiveSourceUrl(video);
  const canReplace = can("download") && Boolean(sourceUrl);
  const lookup = useQuery({
    queryKey: queryKeys.preview.download(sourceUrl ?? ""),
    queryFn: ({ signal }) => api.previewDownload(sourceUrl ?? "", { signal }),
    enabled: canReplace && shown === "library",
  });
  const offered = lookup.data;
  // Offering every quality until the answer is there, most would vanish again.
  const asking =
    canReplace &&
    !offered &&
    !lookup.isError &&
    lookup.fetchStatus !== "paused";

  const places: DownloadPlace[] = [];
  if (video.id > 0) {
    const missing = video.status === "missing";
    // Unknown for sound alone, and nothing is there for a missing file.
    const current =
      video.height_px && !missing ? presetForHeight(video.height_px) : null;
    const quality = picked ?? current ?? actions.currentPreset;
    const presets = orderedPresets(
      offered?.available_presets?.length
        ? offered.available_presets
        : actions.presets
    );
    const size = formatSize(offered?.preset_sizes?.[quality] ?? null);
    const job = jobs.find(
      (j) => j.replace_video_id === video.id && isActiveJob(j, progress[j.id])
    );
    const live = job ? progress[job.id] : undefined;
    const percent = downloadProgressPercent(
      live?.progress ?? job?.progress,
      live?.downloaded_bytes,
      live?.total_bytes
    );
    places.push({
      id: "library",
      name: "Library",
      icon: <LibraryPlaceIcon />,
      detail: !job
        ? missing
          ? "The file is not there"
          : libraryDetail
        : live?.status === "processing"
          ? downloadProcessingLabel(live.stage)
          : live?.status === "queued"
            ? "Waiting"
            : `${missing ? "Downloading" : "Replacing"} ${percent}%`,
      progress: job ? percent / 100 : null,
      saved: false,
      asking: asking && !job,
      qualities:
        canReplace && !asking && !job
          ? presets.map((preset) => ({
              preset,
              label: qualityLabel(
                preset,
                preset === current ? video.height_px : null
              ),
              size:
                formatSize(offered?.preset_sizes?.[preset] ?? null) ||
                undefined,
            }))
          : [],
      quality,
      onQuality: setPicked,
      action: job
        ? {
            label: "Cancel download",
            kind: "stop",
            disabled: !can("download"),
            run: () => cancelJob(job.id),
          }
        : !canReplace || quality === current
          ? {
              label: missing
                ? "No link to download it from"
                : "Already in your library",
              kind: "plain",
              disabled: true,
              run: () => undefined,
            }
          : {
              label: `${missing ? "Download" : `Replace with ${qualityLabel(quality)}`}${size ? ` · ${size}` : ""}`,
              kind: "start",
              confirm: missing
                ? undefined
                : () =>
                    confirm({
                      title: `Replace it with ${qualityLabel(quality)}?`,
                      body: "The file in your library is replaced once the new one has downloaded. Its title, notes and other details stay.",
                      confirmLabel: "Replace",
                    }),
              run: () => actions.onRedownload(quality),
            },
    });
  }

  if (can("offline_download") && video.status !== "missing") {
    // With an H.264 copy it is the device's choice which of the two it gets.
    const size = video.has_compat ? "" : formatSize(video.file_size);
    places.push({
      ...device.base,
      qualities: [],
      quality: null,
      ...(device.copy ?? {
        detail: device.failed
          ? "The download failed"
          : deviceDetail(device.supported),
        failed: device.failed,
        progress: null,
        saved: false,
        action: {
          label: `${device.failed ? "Try again" : "Download"}${size ? ` · ${size}` : ""}`,
          kind: device.supported ? ("start" as const) : ("plain" as const),
          run: async () => {
            if (!device.supported) {
              triggerBrowserDownload(downloadFileUrl(video.id));
              return;
            }
            if (offline) {
              showToast("Reconnect to download videos");
              return;
            }
            try {
              await offlineManager.download(video);
            } catch (err) {
              showError(err instanceof Error ? err.message : "Download failed");
            }
          },
        },
      }),
    });
  }
  return places;
}
