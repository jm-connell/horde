import { useRef, useState, type ReactNode } from "react";
import AddToPlaylist from "../../components/AddToPlaylist";
import BackLink from "../../components/BackLink";
import { button } from "../../components/buttons";
import DownloadMenu from "../../components/download/DownloadMenu";
import {
  overallProgress,
  type DownloadPlace,
  type PlaceId,
} from "../../components/download/places";
import SubscribeLine from "../../components/download/SubscribeLine";
import { ArrowIcon } from "../../components/icons";
import MoreMenu from "../../components/MoreMenu";
import VideoActionItems from "../../components/VideoActionItems";
import VideoEditForm from "../../components/VideoEditForm";
import { useIsMobile } from "../../hooks/useIsMobile";
import type { Video } from "../../types";
import { MENU_ITEM } from "../../uiMenu";
import StreamActionItems from "./StreamActionItems";
import { useLibraryPlaces } from "./useLibraryPlaces";
import type { StreamDownload } from "./useStreamDownload";
import { useStreamPlaces } from "./useStreamPlaces";
import type { WatchActionsState } from "./useWatchActions";
import type { WatchSource } from "./useWatchVideo";

/**
 * The actions of any video, in one order: back, playlist, download, •••. Where
 * there is room they are a row of buttons; on a phone all of them are items of
 * the ••• menu, whose button sits at the end of the details line.
 */
function Actions({
  back,
  backLabel,
  playlist,
  places,
  onShowPlace,
  subscribe,
  menuAlign,
  menuHeight,
  items,
}: {
  back: string;
  backLabel: string;
  /** What to add to a playlist; null: nothing can be. */
  playlist: { videoId: number } | { streamUrl: string } | null;
  /** Where it can be downloaded to; empty: nothing to open a panel for. */
  places: DownloadPlace[];
  onShowPlace?: (place: PlaceId | null) => void;
  /** Under the Download panel's buttons. */
  subscribe: ReactNode;
  menuAlign: "left" | "right";
  menuHeight: number;
  /** The rest of the menu; null: there is no more. */
  items: ((close: () => void) => ReactNode) | null;
}) {
  const phone = useIsMobile();
  const progress = overallProgress(places);
  const status =
    progress !== null
      ? "active"
      : places.some((p) => p.saved)
        ? "saved"
        : "none";
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [panel, setPanel] = useState<"playlist" | "download" | null>(null);
  // Not open again when a window made wider gets narrow.
  if (!phone && panel) setPanel(null);

  if (!phone)
    return (
      <div
        data-horde="watch-actions"
        data-download={status}
        className="relative flex flex-wrap items-stretch gap-2 whitespace-nowrap"
      >
        <BackLink
          to={back}
          label={backLabel}
          className={`${button("secondary")} inline-flex items-center`}
        >
          <ArrowIcon />
        </BackLink>
        {playlist && <AddToPlaylist {...playlist} />}
        {places.length > 0 && (
          <DownloadMenu places={places} onShow={onShowPlace}>
            {subscribe}
          </DownloadMenu>
        )}
        {items && (
          <MoreMenu align={menuAlign} estimatedHeight={menuHeight}>
            {items}
          </MoreMenu>
        )}
      </div>
    );

  const from = (which: "playlist" | "download") => ({
    triggerRef,
    open: panel === which,
    // One that closes late (a slow answer) leaves the other alone.
    onClose: () => setPanel((open) => (open === which ? null : open)),
  });
  return (
    <div data-horde="watch-actions" data-download={status} className="relative">
      <MoreMenu
        inline
        align="right"
        estimatedHeight={menuHeight + 110}
        progress={progress}
        triggerRef={triggerRef}
      >
        {(close) => (
          <>
            <BackLink to={back} label={backLabel} inMenu className={MENU_ITEM}>
              Back
            </BackLink>
            {playlist && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  close();
                  setPanel("playlist");
                }}
                className={MENU_ITEM}
              >
                Add to playlist…
              </button>
            )}
            {places.length > 0 && (
              <button
                type="button"
                role="menuitem"
                data-horde="download-button"
                data-status={status}
                onClick={() => {
                  close();
                  setPanel("download");
                }}
                className={`${MENU_ITEM} tabular-nums`}
              >
                {progress !== null
                  ? `Downloading ${Math.round(progress * 100)}%`
                  : status === "saved"
                    ? "Downloaded"
                    : "Download…"}
              </button>
            )}
            {items?.(close)}
          </>
        )}
      </MoreMenu>
      {playlist && <AddToPlaylist {...playlist} from={from("playlist")} />}
      {places.length > 0 && (
        <DownloadMenu
          places={places}
          onShow={onShowPlace}
          from={from("download")}
        >
          {subscribe}
        </DownloadMenu>
      )}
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
    (p) => !p.action.disabled || p.qualities.length > 0 || p.asking
  );
  return (
    <Actions
      back="/"
      backLabel="Back to library"
      playlist={video.id > 0 ? { videoId: video.id } : null}
      places={useful ? places : []}
      onShowPlace={setShown}
      subscribe={
        <SubscribeLine channelUrl={video.channel_url} channel={video.channel} />
      }
      menuAlign="left"
      menuHeight={360}
      items={
        video.id > 0
          ? (close) => (
              <VideoActionItems
                video={video}
                close={close}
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
            )
          : null
      }
    />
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
    <Actions
      back={
        channelParam ? `/?channel=${encodeURIComponent(channelParam)}` : "/"
      }
      backLabel="Back"
      playlist={live ? null : { streamUrl: source.url }}
      places={live ? [] : places}
      subscribe={
        <SubscribeLine
          channelUrl={source.meta.channel_url}
          channel={source.meta.channel}
        />
      }
      menuAlign="right"
      menuHeight={220}
      items={(close) => (
        <StreamActionItems
          url={source.url}
          meta={source.meta}
          close={close}
          onSaveClip={onSaveClip}
        />
      )}
    />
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
      // It can open below the edge of the screen.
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
