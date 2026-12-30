import { withBase } from "../basePath";
import type { Playlist, Video } from "../types";
import { youtubeThumbnailUrl } from "../utils";

/** HLS master playlist of a followed channel's live stream (by YouTube video id). */
export function liveMasterUrl(videoId: string): string {
  return withBase(`/api/live/${videoId}/master.m3u8`);
}

/**
 * Where to ask which qualities a live stream's master playlist lists now
 * (null for a URL that is not one).
 */
export function liveVariantsUrl(masterUrl: string): string | null {
  const name = "/master.m3u8";
  return masterUrl.endsWith(name)
    ? `${masterUrl.slice(0, -name.length)}/variants`
    : null;
}

export function thumbnailUrl(video: Video): string | null {
  return video.has_thumbnail ? withBase(`/api/thumbnails/${video.id}`) : null;
}

/** ~320px JPEG for download-list tiles; falls back to full size if missing. */
export function listThumbnailUrl(videoId: number): string {
  return withBase(`/api/thumbnails/${videoId}?size=sm`);
}

export function playlistCoverUrl(playlist: Playlist): string | null {
  if (!playlist.has_thumbnail) {
    // Nothing downloaded gives a cover: the first streamed video's YouTube one.
    return playlist.cover_youtube_id
      ? youtubeThumbnailUrl(playlist.cover_youtube_id)
      : null;
  }
  if (playlist.has_custom_cover) {
    return withBase(`/api/playlists/${playlist.id}/thumbnail?v=c`);
  }
  if (playlist.thumbnail_video_id) {
    return listThumbnailUrl(playlist.thumbnail_video_id);
  }
  return null;
}

/** A profile picture; the version in the URL changes on every upload. */
export function avatarUrl(userId: number, version: number): string {
  return withBase(`/api/auth/avatar/${userId}?v=${version}`);
}

export function spritesMetaUrl(id: number): string {
  return withBase(`/api/videos/${id}/sprites/meta`);
}

export function spritesImageUrl(id: number): string {
  return withBase(`/api/videos/${id}/sprites`);
}

/**
 * Add a signed media token (`GET /api/videos/{id}/media-token`) to a media URL.
 * Only for URLs handed to a Cast or AirPlay receiver, which send no cookies; the
 * page's own `<video>` keeps using the cookie so offline cache keys do not change.
 */
export function withMediaToken(url: string, token: string): string {
  const parsed = new URL(url, window.location.origin);
  parsed.searchParams.set("mt", token);
  return /^[a-z][a-z0-9+.-]*:/i.test(url)
    ? parsed.href
    : `${parsed.pathname}${parsed.search}`;
}

export function absoluteUrl(path: string): string {
  return new URL(withBase(path), window.location.origin).href;
}

/** Whether a host name means the computer itself, which no other device can open. */
export function isLoopbackHost(hostname: string): boolean {
  return /^(localhost|.+\.localhost|127(\.\d+){3}|\[::1\])$/i.test(hostname);
}

export type Rendition = "original" | "compat";

export function streamUrl(
  id: number,
  rendition: Rendition = "original"
): string {
  return withBase(
    rendition === "compat"
      ? `/api/videos/${id}/stream?rendition=compat`
      : `/api/videos/${id}/stream`
  );
}

export function previewStreamUrl(url: string): string {
  return withBase(`/api/preview/stream?url=${encodeURIComponent(url)}`);
}

export function previewManifestUrl(url: string): string {
  return withBase(`/api/preview/manifest?url=${encodeURIComponent(url)}`);
}

export function previewSubtitleUrl(url: string, lang: string): string {
  return withBase(
    `/api/preview/subtitles?url=${encodeURIComponent(url)}&lang=${encodeURIComponent(lang)}`
  );
}

export function downloadFileUrl(id: number): string {
  return withBase(`/api/videos/${id}/file`);
}

export function deviceDownloadFileUrl(jobId: number): string {
  return withBase(`/api/downloads/${jobId}/file`);
}

export function deviceSubtitleUrl(jobId: number, lang: string): string {
  return withBase(
    `/api/downloads/${jobId}/subtitles/${encodeURIComponent(lang)}`
  );
}

export function triggerBrowserDownload(url: string): void {
  const a = document.createElement("a");
  a.href = withBase(url);
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function subtitleUrl(id: number, lang: string): string {
  return withBase(`/api/videos/${id}/subtitles/${encodeURIComponent(lang)}`);
}
