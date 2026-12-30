import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "../queries/keys";
import { usePlaylists } from "../queries/playlists";
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { api } from "../api";
import { MenuScroll } from "./MenuFlyout";
import { FlipMenuPanel, useFlipMenu } from "../hooks/useFlipMenu";
import { LockIcon } from "./playlistChrome";
import { button } from "./buttons";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

const defaultButtonClass = button("secondary");

/** Adds a library video (`videoId`) or, from a stream's page, its link (`streamUrl`). */
export default function AddToPlaylist({
  videoId,
  streamUrl,
  label = "+ Playlist",
  buttonClassName = defaultButtonClass,
  onOpenChange,
  from,
}: {
  videoId?: number;
  streamUrl?: string;
  label?: string;
  buttonClassName?: string;
  onOpenChange?: (open: boolean) => void;
  /** Opened by an item of that button's menu, over which it opens: it has no
   *  button of its own then. */
  from?: {
    triggerRef: RefObject<HTMLButtonElement | null>;
    open: boolean;
    onClose: () => void;
  };
}) {
  const [ownOpen, setOwnOpen] = useState(false);
  const open = from ? from.open : ownOpen;
  const close = () => (from ? from.onClose() : setOwnOpen(false));
  const closeRef = useRef(close);
  closeRef.current = close;
  const { showToast, showError } = useToast();
  const queryClient = useQueryClient();
  const { editable: playlists, isSuccess, isError } = usePlaylists(open);
  const [status, setStatus] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  // What the server makes of a new one when nobody chooses.
  const shared = useAuth().can("manage_playlists");
  const hintId = useId();
  const { flip, anchorRef } = useFlipMenu(open, close, 320);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    onOpenChange?.(open);
  }, [open, onOpenChange]);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      const t = e.target as Node;
      if (anchorRef.current?.contains(t)) return;
      if (t instanceof Element && t.closest("[data-horde='flip-menu']")) return;
      closeRef.current();
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open, anchorRef]);

  const add = async (playlistId: number, name: string) => {
    try {
      if (videoId != null) await api.addToPlaylist(playlistId, videoId);
      else if (streamUrl) await api.addUrlToPlaylist(playlistId, streamUrl);
      else return;
      void queryClient.invalidateQueries({
        queryKey: queryKeys.playlists.all,
      });
      if (from) showToast(`Added to ${name}`);
      else {
        setStatus(`Added to ${name}`);
        setTimeout(() => setStatus(null), 2000);
      }
      close();
    } catch {
      if (from) showError("Could not add it to the playlist");
      else setStatus("Failed to add");
    }
  };

  const creating = useRef(false);
  const createAndAdd = async () => {
    if (!newName.trim() || creating.current) return;
    creating.current = true;
    try {
      const pl = await api.createPlaylist(newName.trim());
      setNewName("");
      await add(pl.id, pl.name);
    } catch {
      if (from) showError("Could not create the playlist");
      else setStatus("Failed to create");
    } finally {
      creating.current = false;
    }
  };

  return (
    <div
      className={
        from ? "pointer-events-none absolute inset-0" : "relative shrink-0"
      }
      ref={anchorRef}
    >
      {!from && (
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOwnOpen((v) => !v)}
          aria-haspopup="dialog"
          aria-expanded={open}
          className={buttonClassName}
        >
          {label}
        </button>
      )}
      {status && !open && (
        <span className="pointer-events-none absolute bottom-full left-1/2 mb-1 -translate-x-1/2 whitespace-nowrap text-xs text-accent">
          {status}
        </span>
      )}
      <FlipMenuPanel
        open={open}
        flip={flip}
        align={from ? "right" : "left"}
        className="w-64"
        menu={{
          kind: "popup",
          label: "Add to playlist",
          onClose: close,
          triggerRef: from?.triggerRef ?? triggerRef,
        }}
      >
        <MenuScroll className="max-h-48" revision={playlists.length}>
          {playlists.length === 0 ? (
            <p className="px-3 py-2 text-xs text-muted">
              {isSuccess
                ? "No playlists yet."
                : isError
                  ? "Could not load your playlists."
                  : "Loading…"}
            </p>
          ) : (
            playlists.map((p) => (
              <button
                key={p.id}
                onClick={() => add(p.id, p.name)}
                className="flex w-full items-center gap-1.5 px-3 py-1.5 text-left text-sm text-gray-200 hover:bg-ink-700"
              >
                <span className="min-w-0 flex-1 truncate">{p.name}</span>
                {p.visibility === "private" && (
                  <span title="Private" className="shrink-0 text-muted">
                    <LockIcon />
                    <span className="sr-only">Private</span>
                  </span>
                )}
              </button>
            ))
          )}
        </MenuScroll>
        <div className="flex gap-1 border-t border-ink-700 p-2">
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && createAndAdd()}
            placeholder="New playlist"
            aria-describedby={hintId}
            className="min-w-0 flex-1 rounded-sm border border-ink-700 bg-ink-950 px-2 py-1 text-sm text-gray-100 outline-hidden focus:border-accent"
          />
          <button
            onClick={createAndAdd}
            className={`${button("primary", "xs")} shrink-0`}
          >
            Add
          </button>
        </div>
        <p id={hintId} className="px-3 pb-2 text-xs text-muted">
          {shared
            ? "A new playlist is App-wide: everyone can see it. You can change that under Playlists."
            : "A new playlist is private: only you can see it."}
        </p>
      </FlipMenuPanel>
    </div>
  );
}
