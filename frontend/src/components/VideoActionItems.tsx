import {
  absoluteUrl,
  api,
  downloadFileUrl,
  triggerBrowserDownload,
} from "../api";
import { useAuth } from "../context/AuthContext";
import { useSettings } from "../hooks/useSettings";
import { useToast } from "../context/ToastContext";
import { useCopyLink } from "../hooks/useCopyLink";
import { extractYouTubeId } from "../hooks/useSponsorBlock";
import type { Video } from "../types";
import { useAiStatus } from "../queries/status";
import { MENU_ITEM } from "../uiMenu";
import { effectiveSourceUrl, safeHref } from "../utils";
import { CheckIcon, ExternalIcon } from "./icons";

function sourceLinkLabel(video: Video): string {
  const platform = (video.platform || "").toLowerCase();
  if (
    extractYouTubeId(video.source_url, video.file_path) ||
    platform.includes("youtube")
  ) {
    return "Open on YouTube";
  }
  if (platform) {
    const name = platform.replace(/ie$/, "").replace(/_/g, " ");
    const pretty = name.charAt(0).toUpperCase() + name.slice(1);
    return `Open on ${pretty}`;
  }
  return "Source link";
}

interface Props {
  video: Video;
  /** Closes the menu, before what an item does. */
  close: () => void;
  onEdit: () => void;
  onAddNote: () => void;
  onNormalizeVolume?: () => void;
  onDelete: () => void;
  onVideoUpdated?: (video: Video) => void;
  /** Save part of it as its own video (YouTube videos, with download). */
  onSaveClip?: () => void;
}

/** What the ••• menu under a library video offers. */
export default function VideoActionItems({
  video,
  close,
  onEdit,
  onAddNote,
  onNormalizeVolume,
  onDelete,
  onVideoUpdated,
  onSaveClip,
}: Props) {
  const { can, user } = useAuth();
  const source = user?.hide_youtube_links
    ? undefined
    : safeHref(video.source_url);
  const [settings, update] = useSettings();
  const { showToast, showError } = useToast();
  const copyLink = useCopyLink();
  const aiReady = useAiStatus({ enabled: can("use_ai") }).data?.configured;
  const canNormalize =
    can("download") && Boolean(effectiveSourceUrl(video) && onNormalizeVolume);

  const downloadFile = () => {
    triggerBrowserDownload(downloadFileUrl(video.id));
    close();
  };

  const refreshTags = async () => {
    close();
    try {
      const updated = await api.refreshVideoTags(video.id);
      onVideoUpdated?.(updated);
      showToast("Tag refresh queued");
    } catch {
      showError("Could not refresh tags");
    }
  };

  return (
    <>
      {can("edit_metadata") && (
        <button
          onClick={() => {
            onEdit();
            close();
          }}
          role="menuitem"
          className={MENU_ITEM}
        >
          Edit details
        </button>
      )}
      {can("edit_metadata") && (
        <button
          onClick={() => {
            onAddNote();
            close();
          }}
          role="menuitem"
          className={MENU_ITEM}
        >
          {video.notes ? "Edit note" : "Add note"}
        </button>
      )}
      <button
        onClick={() => {
          update({ autoplayRelated: !settings.autoplayRelated });
          close();
        }}
        role="menuitemcheckbox"
        aria-checked={settings.autoplayRelated}
        className={MENU_ITEM}
      >
        Autoplay related{" "}
        {settings.autoplayRelated && <CheckIcon className="align-[-0.125em]" />}
      </button>
      {can("use_ai") && aiReady && (
        <button onClick={refreshTags} role="menuitem" className={MENU_ITEM}>
          Refresh tags (AI)
        </button>
      )}
      {onSaveClip && (
        <button
          onClick={() => {
            close();
            onSaveClip();
          }}
          role="menuitem"
          className={MENU_ITEM}
        >
          Save a clip…
        </button>
      )}
      {canNormalize && (
        <button
          onClick={() => {
            onNormalizeVolume?.();
            close();
          }}
          role="menuitem"
          className={MENU_ITEM}
        >
          Normalize volume
        </button>
      )}
      {can("offline_download") && (
        <button onClick={downloadFile} role="menuitem" className={MENU_ITEM}>
          Save as a video file
        </button>
      )}
      <button
        onClick={() => {
          close();
          void copyLink(absoluteUrl(`/watch/${video.id}`));
        }}
        role="menuitem"
        className={MENU_ITEM}
      >
        Copy link
      </button>
      {source && (
        <a
          href={source}
          target="_blank"
          rel="noreferrer"
          onClick={() => close()}
          role="menuitem"
          className={MENU_ITEM}
        >
          {sourceLinkLabel(video)} <ExternalIcon className="align-[-0.125em]" />
        </a>
      )}
      {can("delete_videos") && (
        <button
          onClick={() => {
            close();
            onDelete();
          }}
          role="menuitem"
          className="block w-full px-4 py-2 text-left text-sm text-danger hover:bg-danger/10"
        >
          Delete
        </button>
      )}
    </>
  );
}
