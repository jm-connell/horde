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
    setPlaylistList(queryClient, (prev) =>
      prev.some((row) => row.id === created.id) ? prev : [...prev, created]
    );
    setExpandedId(created.id);
    void load();
  };

  const reorderMutation = useMutation({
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

  const dropOn = (group: Playlist[], id: number) => {
    const fromId = playlistDragFrom.current;
    playlistDragFrom.current = null;
    setDraggingId(null);
    setDragOverId(null);
    if (fromId == null || fromId === id) return;
    const reordered = moveItem(
      group,
      group.findIndex((row) => row.id === fromId),
      group.findIndex((row) => row.id === id)
    );
    if (reordered === group) return;
    // The group takes the places it already held in the full list.
    const inGroup = new Set(group.map((row) => row.id));
    const queue = [...reordered];
    setPlaylistList(queryClient, (prev) =>
      prev.map((row) => (inGroup.has(row.id) ? queue.shift()! : row))
    );
    reorderMutation.mutate(reordered.map((row) => row.id));
  };

  return (
    <div className="mx-auto max-w-5xl">
      <h1 className="mb-4 text-2xl font-bold text-gray-100">Playlists</h1>
      <NewPlaylist onCreated={addToList} />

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
