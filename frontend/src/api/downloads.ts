import type {
  ClipCreate,
  DownloadBulkResult,
  DownloadJob,
  DownloadOverrides,
  DownloadPreview,
  DownloadQueueStatus,
  StreamPreviewMeta,
  Video,
} from "../types";
import { type ReadOptions, request, send } from "./client";
import type { ApiResponse } from "./typed";
import { liveMasterUrl, previewManifestUrl } from "./urls";

export const downloadsApi = {
  listPresets(opts?: ReadOptions): Promise<string[]> {
    return request<string[]>("/api/downloads/presets", opts);
  },

  /** ``background``: a lookup nobody is waiting on (a feed card's badge), which
   *  the server runs after the videos people are opening. */
  previewDownload(
    url: string,
    opts?: ReadOptions & { background?: boolean }
  ): Promise<DownloadPreview> {
    const bg = opts?.background ? "&background=true" : "";
    return request<DownloadPreview>(
      `/api/downloads/preview?url=${encodeURIComponent(url)}${bg}`,
      { signal: opts?.signal }
    );
  },

  /** ``background``: a lookup nobody is waiting on yet (a hover warm-up),
   *  which the server runs after the videos people are opening. */
  getPreviewMeta(
    url: string,
    opts?: ReadOptions & { background?: boolean }
  ): Promise<StreamPreviewMeta> {
    const bg = opts?.background ? "&background=true" : "";
    return request<StreamPreviewMeta>(
      `/api/preview/meta?url=${encodeURIComponent(url)}${bg}`,
      { signal: opts?.signal }
    );
  },

  /** Have the server build a stream's DASH manifest ahead of playback (a hover
   *  warm-up); the manifest itself is not needed here. */
  async warmPreviewManifest(url: string): Promise<void> {
    const resp = await send(previewManifestUrl(url));
    await resp.body?.cancel();
  },

  /** Have the server open a live broadcast's session ahead of playback (a hover
   *  warm-up): its first playlists, the DVR probe and the 1440p/2160p lookup
   *  start now. The playlist itself is not needed here. */
  async warmLiveStream(videoId: string): Promise<void> {
    const resp = await send(liveMasterUrl(videoId));
    await resp.body?.cancel();
  },

  createDownload(
    url: string,
    quality_preset: string,
    overrides: DownloadOverrides = {}
  ): Promise<DownloadJob> {
    return request<DownloadJob>("/api/downloads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, quality_preset, ...overrides }),
    });
  },

  /** Queue part of a stream as its own library video. */
  createClip(clip: ClipCreate): Promise<DownloadJob> {
    return request<DownloadJob>("/api/downloads/clips", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(clip),
    });
  },

  bulkCreateDownloads(
    urls: string[],
    quality_preset: string,
    extra: {
      destination?: DownloadJob["destination"];
      normalize_volume?: boolean;
      video_codec?: string;
    } = {}
  ): Promise<DownloadBulkResult> {
    return request<DownloadBulkResult>("/api/downloads/bulk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls, quality_preset, ...extra }),
    });
  },

  listJobs(opts?: ReadOptions): Promise<DownloadJob[]> {
    return request<DownloadJob[]>("/api/downloads", opts);
  },

  getJob(jobId: number): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}`);
  },

  /** Take all waiting downloads off the queue (a member: their own). */
  cancelWaiting(): Promise<{ cancelled: number }> {
    return request("/api/downloads/cancel-waiting", { method: "POST" });
  },

  /** One quality for all waiting downloads (a member: their own). */
  changeWaitingQuality(quality_preset: string): Promise<{ changed: number }> {
    return request("/api/downloads/waiting-quality", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quality_preset }),
    });
  },

  /** Put a waiting download right after another one (null: first). */
  moveJob(jobId: number, afterId: number | null): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}/move`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ after_id: afterId }),
    });
  },

  updateJob(jobId: number, overrides: DownloadOverrides): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(overrides),
    });
  },

  cancelJob(jobId: number): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}/cancel`, {
      method: "POST",
    });
  },

  retryJob(
    jobId: number,
    overrides: DownloadOverrides = {}
  ): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}/retry`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(overrides),
    });
  },

  changeJobQuality(
    jobId: number,
    quality_preset: string
  ): Promise<DownloadJob> {
    return request<DownloadJob>(`/api/downloads/${jobId}/quality`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quality_preset }),
    });
  },

  dismissJob(jobId: number): Promise<void> {
    return request<void>(`/api/downloads/${jobId}`, { method: "DELETE" });
  },

  /** `everyone`: other people's too, for an administrator. */
  dismissFinished(
    everyone = false
  ): Promise<ApiResponse<"/api/downloads/dismiss-finished", "post">> {
    return request(
      `/api/downloads/dismiss-finished${everyone ? "?everyone=true" : ""}`,
      { method: "POST" }
    );
  },

  getQueueStatus(opts?: ReadOptions): Promise<DownloadQueueStatus> {
    return request<DownloadQueueStatus>("/api/downloads/queue/status", opts);
  },

  pauseQueue(): Promise<DownloadQueueStatus> {
    return request<DownloadQueueStatus>("/api/downloads/queue/pause", {
      method: "POST",
    });
  },

  resumeQueue(): Promise<DownloadQueueStatus> {
    return request<DownloadQueueStatus>("/api/downloads/queue/resume", {
      method: "POST",
    });
  },

  redownloadVideo(
    id: number,
    quality_preset: string,
    normalize_volume = false,
    video_codec?: string
  ): Promise<Video> {
    return request<Video>(`/api/videos/${id}/redownload`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quality_preset, normalize_volume, video_codec }),
    });
  },
};
