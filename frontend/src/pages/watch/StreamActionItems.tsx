import { absoluteUrl } from "../../api";
import { ExternalIcon } from "../../components/icons";
import { useAuth } from "../../context/AuthContext";
import { usePlaybackActions } from "../../context/PlaybackContext";
import { useToast } from "../../context/ToastContext";
import { useCopyLink } from "../../hooks/useCopyLink";
import { extractYouTubeId } from "../../hooks/useSponsorBlock";
import type { StreamPreviewMeta } from "../../types";
import { MENU_ITEM } from "../../uiMenu";
import { isYoutubeUrl, safeHref } from "../../utils";

/** What the ••• menu under a streamed video offers. */
export default function StreamActionItems({
  url,
  meta,
  close,
  onSaveClip,
}: {
  url: string;
  meta: StreamPreviewMeta;
  /** Closes the menu, before what an item does. */
  close: () => void;
  /** Live and past streams can be clipped. */
  onSaveClip?: () => void;
}) {
  const { addToQueue } = usePlaybackActions();
  const { showToast } = useToast();
  const copyLink = useCopyLink();
  const address = safeHref(meta.source_url ?? url);
  const hideYoutube = useAuth().user?.hide_youtube_links;
  const link = hideYoutube && isYoutubeUrl(address) ? undefined : address;
  const onYouTube = Boolean(link && extractYouTubeId(link, ""));

  const queue = () => {
    close();
    addToQueue({
      queue_kind: "stream",
      url,
      href: `/watch?${new URLSearchParams({ url, channel: meta.channel ?? "" })}`,
      title: meta.title || "Untitled",
      channel: meta.channel ?? null,
      thumbnail: meta.thumbnail_url ?? null,
      duration: meta.duration ?? null,
    });
    showToast("Added to the queue");
  };
  const copy = (address: string) => {
    close();
    void copyLink(address);
  };

  return (
    <>
      {!meta.is_live && (
        <button
          type="button"
          role="menuitem"
          onClick={queue}
          className={MENU_ITEM}
        >
          Add to queue
        </button>
      )}
      <button
        type="button"
        role="menuitem"
        onClick={() =>
          copy(absoluteUrl(`/watch?${new URLSearchParams({ url })}`))
        }
        className={MENU_ITEM}
      >
        Copy link
      </button>
      {link && (
        <button
          type="button"
          role="menuitem"
          onClick={() => copy(link)}
          className={MENU_ITEM}
        >
          {onYouTube ? "Copy YouTube link" : "Copy source link"}
        </button>
      )}
      {link && (
        <a
          role="menuitem"
          href={link}
          target="_blank"
          rel="noreferrer"
          onClick={() => close()}
          className={MENU_ITEM}
        >
          {onYouTube ? "Open on YouTube" : "Open the source"}{" "}
          <ExternalIcon className="align-[-0.125em]" />
        </a>
      )}
      {onSaveClip && (
        <button
          type="button"
          role="menuitem"
          onClick={() => {
            close();
            onSaveClip();
          }}
          className={MENU_ITEM}
        >
          Save a clip…
        </button>
      )}
    </>
  );
}
