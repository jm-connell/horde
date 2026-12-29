import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import AddToPlaylist from "../../components/AddToPlaylist";
import { button } from "../../components/buttons";
import DownloadMenu from "../../components/download/DownloadMenu";
import type { PlaceId } from "../../components/download/places";
import SubscribeLine from "../../components/download/SubscribeLine";
import { ArrowIcon } from "../../components/icons";
import VideoActionsMenu from "../../components/VideoActionsMenu";
import VideoEditForm from "../../components/VideoEditForm";
import type { Video } from "../../types";
import StreamMenu from "./StreamMenu";
import { useLibraryPlaces } from "./useLibraryPlaces";
import type { StreamDownload } from "./useStreamDownload";
import { useStreamPlaces } from "./useStreamPlaces";
import type { WatchActionsState } from "./useWatchActions";
import type { WatchSource } from "./useWatchVideo";

/** The buttons under any video, in one order: back, playlist, download, •••. */
function Row({
  back,
  backLabel,
  children,
}: {
  back: string;
  backLabel: string;
  children: ReactNode;
}) {
  return (
    <div
      data-horde="watch-actions"
      className="relative flex flex-wrap items-stretch gap-2 whitespace-nowrap"
    >
      <Link
        to={back}
        aria-label={backLabel}
        title={backLabel}
        className={`${button("secondary")} inline-flex items-center`}
      >
        <ArrowIcon />
      </Link>
      {children}
    </div>
  );
}

export function LibraryButtons({
  video,
  actions,
  onVideoUpdated,
  onSaveClip,
}: {
  video: Video;
  actions: WatchActionsState;
  onVideoUpdated: (video: Video) => void;
  /** Open the clip picker (a downloaded YouTube video). */
  onSaveClip?: () => void;
}) {
  const [shown, setShown] = useState<PlaceId | null>(null);
  const places = useLibraryPlaces(video, actions, shown);
  // Alone, "already in your library" is nothing to open a panel for.
  const useful = places.some(
    (p) => !p.action.disabled || p.qualities.length > 0
  );
  return (
    <Row back="/" backLabel="Back to library">
      {video.id > 0 && <AddToPlaylist videoId={video.id} />}
      {useful && (
        <DownloadMenu places={places} onShow={setShown}>
          <SubscribeLine
            channelUrl={video.channel_url}
            channel={video.channel}
          />
        </DownloadMenu>
      )}
      {video.id > 0 && (
        <VideoActionsMenu
          video={video}
          onEdit={() => {
            actions.setEditFocus(undefined);
            actions.setEditing((v) => !v);
          }}
          onAddNote={() => {
            actions.setEditFocus("notes");
            actions.setEditing(true);
          }}
          onNormalizeVolume={actions.onNormalizeVolume}
          onDelete={actions.onDelete}
          onVideoUpdated={onVideoUpdated}
          onSaveClip={onSaveClip}
        />
      )}
    </Row>
  );
}

export function StreamButtons({
  source,
  channelParam,
  download,
  onSaveClip,
}: {
  source: Extract<WatchSource, { kind: "stream" }>;
  channelParam: string;
  download: StreamDownload;
  /** Open the clip picker (a live or past stream). */
  onSaveClip?: () => void;
}) {
  const places = useStreamPlaces(source.url, download);
  // A broadcast still going has no end to download or keep in a playlist.
  const live = Boolean(source.meta.is_live);
  return (
    <Row
      back={
        channelParam ? `/?channel=${encodeURIComponent(channelParam)}` : "/"
      }
      backLabel="Back"
    >
      {!live && <AddToPlaylist streamUrl={source.url} />}
      {!live && places.length > 0 && (
        <DownloadMenu places={places}>
          <SubscribeLine
            channelUrl={source.meta.channel_url}
            channel={source.meta.channel}
          />
        </DownloadMenu>
      )}
      <StreamMenu url={source.url} meta={source.meta} onSaveClip={onSaveClip} />
    </Row>
  );
}

const bringIntoView = (el: HTMLElement | null) =>
  el?.scrollIntoView({ block: "nearest" });

/** The details form, under the title in every layout (moved, it would start over). */
export function EditDetails({
  video,
  actions,
  onVideoUpdated,
}: {
  video: Video;
  actions: WatchActionsState;
  onVideoUpdated: (video: Video) => void;
}) {
  if (!actions.editing) return null;
  const close = () => {
    actions.setEditing(false);
    actions.setEditFocus(undefined);
  };
  return (
    <div
      className="mt-4 scroll-mt-20"
      // On a phone the button that opens it is further down the page.
      ref={bringIntoView}
    >
      <VideoEditForm
        video={video}
        saveLabel="Save changes"
        focusField={actions.editFocus}
        onCancel={close}
        onSaved={(updated) => {
          onVideoUpdated(updated);
          close();
        }}
      />
    </div>
  );
}
