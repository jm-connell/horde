import { useEffect, useState } from "react";
import { deviceDownloadFileUrl, triggerBrowserDownload } from "../../api";
import {
  deviceDetail,
  useDeviceCopy,
} from "../../components/download/devicePlace";
import type {
  DownloadPlace,
  PlaceAction,
} from "../../components/download/places";
import { LibraryPlaceIcon } from "../../components/downloadIcons";
import { useAuth } from "../../context/AuthContext";
import { isActiveJob, useDownloads } from "../../context/DownloadContext";
import { askedHere } from "../../offline/deviceJobs";
import { useOfflineDownloads } from "../../offline/hooks";
import { qualityLabel } from "../../presets";
import type { DownloadJob, ProgressEvent } from "../../types";
import {
  downloadProcessingLabel,
  downloadProgressPercent,
  formatSize,
} from "../../utils";
import { sameVideo } from "../../utils/sameVideo";
import { useLibraryDetail } from "../../components/download/useLibraryDetail";
import type { StreamDownload } from "./useStreamDownload";

/** Where the server is done with a device download, and the device begins. */
const HALF = 0.5;

function jobDetail(live: ProgressEvent | undefined, percent: number): string {
  if (live?.status === "processing") return downloadProcessingLabel(live.stage);
  if (live?.status === "queued") return "Waiting";
  return `Downloading ${percent}%`;
}

/** Where a streamed video can be downloaded: the library, or this device. */
export function useStreamPlaces(
  url: string,
  download: StreamDownload
): DownloadPlace[] {
  const { can, user } = useAuth();
  const { jobs, progress, cancelJob } = useDownloads();
  const libraryDetail = useLibraryDetail();

  /** The job this page saw being fetched, until its copy is there. */
  const [fetched, setFetched] = useState<number | null>(null);
  // The server fetches a device download first, then this device saves it. Not
  // one that another device, or somebody else, asked for.
  const waiting = user ? askedHere(user.id) : [];
  const deviceJob = jobs.reduce<DownloadJob | null>(
    (last, j) =>
      sameVideo(j.url, url) &&
      j.destination === "device" &&
      (waiting.includes(j.id) || j.id === fetched) &&
      j.id > (last?.id ?? 0)
        ? j
        : last,
    null
  );
  const deviceJobId = deviceJob?.id ?? null;
  const fetching =
    deviceJob != null && isActiveJob(deviceJob, progress[deviceJob.id]);
  // A saved copy goes by its job's id, below zero (offline/manager), and
  // outlives the job: it is found by its link, the latest first.
  const savedId = useOfflineDownloads()
    .items.filter((i) => i.videoId < 0 && sameVideo(i.video.source_url, url))
    .reduce<number | null>((id, i) => Math.min(id ?? 0, i.videoId), null);
  const copyId =
    deviceJobId !== null && (fetching || fetched === deviceJobId)
      ? -deviceJobId
      : (savedId ?? 0);
  // Fetched by the server and then saved here: two halves of one bar. A plain
  // file is only fetched; the browser saves it on its own.
  const device = useDeviceCopy(copyId, HALF);
  // Fetched, and the copy not begun: still under way, unless none ever comes
  // (no room, or refused: a toast says why).
  const arrived = device.copy != null || device.failed;
  useEffect(() => {
    if (fetching || arrived) {
      setFetched(fetching ? deviceJobId : null);
      return;
    }
    const timer = window.setTimeout(() => setFetched(null), 10_000);
    return () => window.clearTimeout(timer);
  }, [fetching, arrived, deviceJobId]);
  const fetchedStatus =
    deviceJob && (progress[deviceJob.id]?.status ?? deviceJob.status);
  const handingOver =
    device.supported &&
    !arrived &&
    fetchedStatus === "completed" &&
    fetched === deviceJobId;

  const { activeJob, live, downloadPercent, selectedPreset } = download;
  const size = formatSize(download.presetSizes[selectedPreset]);
  const choice = {
    qualities: download.presets.map((preset) => ({
      preset,
      label: qualityLabel(
        preset,
        // The best there is: nothing is said about the smaller ones.
        preset === download.presets[0] ? download.sourceHeight : null
      ),
      size: formatSize(download.presetSizes[preset]) || undefined,
    })),
    quality: selectedPreset,
    onQuality: download.pickPreset,
  };
  const none = { qualities: [], quality: null };
  const begin = (place: "library" | "device", label: string): PlaceAction => ({
    label: `${label}${size ? ` · ${size}` : ""}`,
    kind: "start",
    confirm: download.confirmLength,
    run: () => download.start(place),
  });
  const cancel = (id: number): PlaceAction => ({
    label: "Cancel download",
    kind: "stop",
    run: () => cancelJob(id),
  });
  /** The server takes one download of a video at a time. */
  const busy = (what: string): PlaceAction => ({
    label: `Wait for the ${what} download`,
    kind: "plain",
    disabled: true,
    run: () => undefined,
  });

  const places: DownloadPlace[] = [];
  if (can("download"))
    places.push({
      id: "library",
      name: "Library",
      icon: <LibraryPlaceIcon />,
      saved: false,
      ...(activeJob
        ? {
            ...none,
            detail: jobDetail(live, downloadPercent),
            progress: downloadPercent / 100,
            action: cancel(activeJob.id),
          }
        : {
            ...choice,
            detail: libraryDetail,
            progress: null,
            action: fetching ? busy("other") : begin("library", "Download"),
          }),
    });
  if (can("offline_download")) {
    const event = deviceJob ? progress[deviceJob.id] : undefined;
    const percent = downloadProgressPercent(
      event?.progress ?? deviceJob?.progress,
      event?.downloaded_bytes,
      event?.total_bytes
    );
    const overall = percent * (device.supported ? HALF : 1);
    const failed = device.failed || deviceJob?.status === "error";
    places.push({
      ...device.base,
      ...(fetching
        ? {
            ...none,
            detail: jobDetail(event, Math.round(overall)),
            progress: overall / 100,
            saved: false,
            action: cancel(deviceJob.id),
          }
        : handingOver
          ? {
              ...none,
              detail: "Saving…",
              progress: HALF,
              saved: false,
              action: { ...busy("current"), label: "Saving…" },
            }
          : device.copy
            ? { ...none, ...device.copy }
            : {
                ...choice,
                detail: failed
                  ? "The download failed"
                  : deviceDetail(device.supported),
                failed,
                progress: null,
                saved: false,
                // A plain file already fetched can be had again.
                other:
                  !device.supported && deviceJob?.status === "completed"
                    ? {
                        label: "Save file again",
                        kind: "plain" as const,
                        run: () =>
                          triggerBrowserDownload(
                            deviceDownloadFileUrl(deviceJob.id)
                          ),
                      }
                    : undefined,
                action: activeJob
                  ? busy("library")
                  : begin("device", failed ? "Try again" : "Download"),
              }),
    });
  }
  return places;
}
