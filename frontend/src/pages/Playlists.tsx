import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../context/AuthContext";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { queryKeys } from "../queries/keys";
import { setPlaylistList, usePlaylists } from "../queries/playlists";
import LoadingIndicator from "../components/LoadingIndicator";
import PlaylistRow from "../components/PlaylistRow";
import type { Playlist } from "../types";
import { moveItem } from "../utils";
import NewPlaylist from "./playlists/NewPlaylist";

export default function Playlists() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const queryClient = useQueryClient();
  const {
    playlists,
    isPending: loading,
    isSuccess,
    isFetching,
  } = usePlaylists();
  const expandedId = Number(params.get("open")) || null;
  // Not judged by a list that is still being read again. Whether there is one
  // this user may not see is not said.
  const unknownOpen =
    params.has("open") &&
    isSuccess &&
    !isFetching &&
    !playlists.some((p) => p.id === expandedId);

  const setExpandedId = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set("open", String(id));
    else next.delete("open");
    setParams(next, { replace: true });
  };

  const load = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.playlists.list });

  const scrolledOpen = useRef<number | null>(null);
  const playlistDragFrom = useRef<number | null>(null);
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const [dragOverId, setDragOverId] = useState<number | null>(null);
  useEffect(() => {
    if (loading || !expandedId || scrolledOpen.current === expandedId) return;
    const el = document.getElementById(`playlist-row-${expandedId}`);
    if (!el) return;
    scrolledOpen.current = expandedId;
    el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [expandedId, loading, playlists.length]);

  const addToList = (created: Playlist) => {
    // First, as the server lists it: right under the box it was made in, so
    // there is nothing to scroll to.
    setPlaylistList(queryClient, (prev) =>
      prev.some((row) => row.id === created.id) ? prev : [created, ...prev]
    );
    scrolledOpen.current = created.id;
    setExpandedId(created.id);
    void load();
  };

  const reorderMutation = useMutation({
    // One at a time, in the order they were made: keys come fast.
    scope: { id: "playlists-order" },
    mutationFn: (ids: number[]) => api.reorderPlaylists(ids),
    onError: () => void load(),
  });

  // Your own playlists and the ones other people share are ordered separately
  // (the server only moves what you can edit), so they are listed apart.
  const isMine = (p: Playlist) => user != null && p.owner?.id === user.id;
  const mine = playlists.filter(isMine);
  const others = playlists.filter((p) => !isMine(p));
  const sections =
    mine.length > 0 && others.length > 0
      ? [
          { title: "Your playlists", items: mine },
          { title: "Shared with everyone", items: others },
        ]
      : [{ title: null, items: playlists }];

  /** Move one of a group's playlists, and save it; false when it cannot go there. */
  const reorder = (group: Playlist[], from: number, to: number) => {
    const reordered = moveItem(group, from, to);
    if (reordered === group) return false;
    // The group takes the places it already held in the full list.
    const inGroup = new Set(group.map((row) => row.id));
    const queue = [...reordered];
    setPlaylistList(queryClient, (prev) =>
      prev.map((row) => (inGroup.has(row.id) ? queue.shift()! : row))
    );
    reorderMutation.mutate(reordered.map((row) => row.id));
    return true;
  };

  const dropOn = (group: Playlist[], id: number) => {
    const fromId = playlistDragFrom.current;
    playlistDragFrom.current = null;
    setDraggingId(null);
    setDragOverId(null);
    if (fromId == null || fromId === id) return;
    reorder(
      group,
      group.findIndex((row) => row.id === fromId),
      group.findIndex((row) => row.id === id)
    );
  };

  const [movedMessage, setMovedMessage] = useState("");
  const movedHandle = useRef<HTMLElement | null>(null);
  const moveBy = (
    group: Playlist[],
    { id, name }: Playlist,
    by: -1 | 1,
    handle: HTMLElement
  ) => {
    const inGroup = new Set(group.map((row) => row.id));
    // The order as it is now: the next key can come before it is drawn.
    const now = (
      queryClient.getQueryData<Playlist[]>(queryKeys.playlists.list) ?? []
    ).filter((row) => inGroup.has(row.id));
    const to = now.findIndex((row) => row.id === id) + by;
    if (!reorder(now, to - by, to)) return;
    movedHandle.current = handle;
    setMovedMessage(`${name} is now ${to + 1} of ${now.length}`);
  };
  // Keep the moved playlist on the screen, once it is drawn in its new place.
  useEffect(() => {
    movedHandle.current?.scrollIntoView({ block: "nearest" });
    movedHandle.current = null;
  }, [playlists]);

  return (
    <div className="mx-auto max-w-5xl">
      <h1 className="mb-4 text-2xl font-bold text-gray-100">Playlists</h1>
      <NewPlaylist onCreated={addToList} />

      <p role="status" className="sr-only">
        {movedMessage}
      </p>
      {unknownOpen && (
        <p
          role="status"
          className="ui-panel mb-4 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3 text-sm text-gray-200"
        >
          This playlist does not exist, or is not shared with you.
        </p>
      )}

      {loading ? (
        <LoadingIndicator />
      ) : playlists.length === 0 ? (
        <p className="py-20 text-center text-muted">No playlists yet.</p>
      ) : (
        <div className="space-y-6">
          {sections.map((section) => (
            <section
              key={section.title ?? "all"}
              aria-label={section.title ?? undefined}
            >
              {section.title && (
                <h2 className="mb-2 text-sm font-medium text-gray-300">
                  {section.title}
                </h2>
              )}
              <div className="space-y-2">
                {section.items.map((p) => (
                  <PlaylistRow
                    key={p.id}
                    playlist={p}
                    open={expandedId === p.id}
                    dragging={draggingId === p.id}
                    dragOver={dragOverId === p.id}
                    onToggle={() =>
                      setExpandedId(expandedId === p.id ? null : p.id)
                    }
                    onPlaylistDragStart={(id) => {
                      playlistDragFrom.current = id;
                      setDraggingId(id);
                    }}
                    onPlaylistDragOver={(id) => {
                      if (playlistDragFrom.current != null) setDragOverId(id);
                    }}
                    onPlaylistDrop={(id) => dropOn(section.items, id)}
                    onPlaylistMove={(by, handle) =>
                      moveBy(section.items, p, by, handle)
                    }
                    onPlaylistDragEnd={() => {
                      playlistDragFrom.current = null;
                      setDraggingId(null);
                      setDragOverId(null);
                    }}
                    onDeleted={() => {
                      setExpandedId(null);
                      setPlaylistList(queryClient, (prev) =>
                        prev.filter((row) => row.id !== p.id)
                      );
                      void load();
                    }}
                  />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
