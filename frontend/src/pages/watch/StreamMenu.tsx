import { useEffect, useRef, useState } from "react";
import { absoluteUrl } from "../../api";
import { button } from "../../components/buttons";
import { ExternalIcon, MoreIcon } from "../../components/icons";
import { MenuScroll } from "../../components/MenuFlyout";
import { usePlaybackActions } from "../../context/PlaybackContext";
import { useToast } from "../../context/ToastContext";
import { useCopyLink } from "../../hooks/useCopyLink";
import { FlipMenuPanel, useFlipMenu } from "../../hooks/useFlipMenu";
import { extractYouTubeId } from "../../hooks/useSponsorBlock";
import type { StreamPreviewMeta } from "../../types";
import { safeHref } from "../../utils";

const itemClass =
  "block w-full px-4 py-2 text-left text-sm text-gray-200 hover:bg-ink-700";

/** The ••• menu under a streamed video. */
export default function StreamMenu({
  url,
  meta,
  onSaveClip,
}: {
  url: string;
  meta: StreamPreviewMeta;
  /** Live and past streams can be clipped. */
  onSaveClip?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { addToQueue } = usePlaybackActions();
  const { showToast } = useToast();
  const copyLink = useCopyLink();
  const { flip, anchorRef } = useFlipMenu(open, () => setOpen(false), 220);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const link = safeHref(meta.source_url ?? url);
  const onYouTube = Boolean(link && extractYouTubeId(link, ""));

  useEffect(() => {
    if (!open) return;
    const onPress = (e: MouseEvent) => {
      const at = e.target as Element;
      if (anchorRef.current?.contains(at)) return;
      if (at.closest("[data-horde='flip-menu']")) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", onPress);
    return () => document.removeEventListener("mousedown", onPress);
  }, [open, anchorRef]);

  const queue = () => {
    setOpen(false);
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
    setOpen(false);
    void copyLink(address);
  };

  return (
    <div className="relative" ref={anchorRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        title="More actions"
        aria-label="More actions"
        aria-haspopup="menu"
        aria-expanded={open}
        className={button("secondary")}
      >
        <MoreIcon />
      </button>
      <FlipMenuPanel
        open={open}
        flip={flip}
        align="right"
        className="w-52"
        menu={{
          label: "Video actions",
          onClose: () => setOpen(false),
          triggerRef,
        }}
      >
        <MenuScroll className="max-h-72 py-1">
          {!meta.is_live && (
            <button
              type="button"
              role="menuitem"
              onClick={queue}
              className={itemClass}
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
            className={itemClass}
          >
            Copy link
          </button>
          {link && (
            <button
              type="button"
              role="menuitem"
              onClick={() => copy(link)}
              className={itemClass}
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
              onClick={() => setOpen(false)}
              className={itemClass}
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
                setOpen(false);
                onSaveClip();
              }}
              className={itemClass}
            >
              Save a clip…
            </button>
          )}
        </MenuScroll>
      </FlipMenuPanel>
    </div>
  );
}
