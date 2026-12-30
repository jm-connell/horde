import { useMemo } from "react";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, type Page } from "../api";
import type { AskChannel, AskSearchHit } from "../types";
import { queryKeys } from "./keys";

/** Passages per page of transcript search. */
export const ASK_SEARCH_PAGE_SIZE = 30;
const NO_HITS: AskSearchHit[] = [];
const BUSY = new Set(["queued", "listing", "indexing"]);

/** True while Horde is still listing or fetching captions for the channel. */
export function isAskChannelBusy(channel: AskChannel): boolean {
  return BUSY.has(channel.status);
}

/**
 * Ask channels with their progress. `poll` refreshes it every few seconds
 * while a channel is indexing (Settings, the channel sheet); search and buttons only need
 * to know which channels exist, so they do not poll.
 */
export function useAskChannels(enabled = true, { poll = false } = {}) {
  return useQuery({
    queryKey: queryKeys.ask.channels,
    queryFn: ({ signal }) => api.askChannels({ signal }),
    enabled,
    refetchInterval: (query) => {
      const data = query.state.data;
      const busy = data?.reading && data.items.some(isAskChannelBusy);
      return poll && busy ? 5000 : false;
    },
  });
}

/** Add, change, limit, pause, resume and remove channels; each refreshes the list. */
export function useAskChannelActions() {
  const qc = useQueryClient();
  const onSuccess = () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: queryKeys.ask.channels }),
      qc.invalidateQueries({ queryKey: queryKeys.follows.subscriptions }),
    ]);
  const add = useMutation({
    mutationFn: (v: { url: string; includeStreams: boolean }) =>
      api.addAskChannel(v.url, v.includeStreams),
    // Turning Ask on also subscribes whoever did it.
    onSuccess: () =>
      Promise.all([
        onSuccess(),
        qc.invalidateQueries({ queryKey: ["follows"] }),
      ]),
  });
  const setStreams = useMutation({
    mutationFn: (v: { id: number; includeStreams: boolean }) =>
      api.setAskChannelStreams(v.id, v.includeStreams),
    onSuccess,
  });
  const setLimit = useMutation({
    mutationFn: (v: { id: number; maxVideos: number | null }) =>
      api.setAskChannelLimit(v.id, v.maxVideos),
    onSuccess,
  });
  const pause = useMutation({
    mutationFn: (id: number) => api.pauseAskChannel(id),
    onSuccess,
  });
  const resume = useMutation({
    mutationFn: (id: number) => api.resumeAskChannel(id),
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.removeAskChannel(id),
    onSuccess,
  });
  return { add, setStreams, setLimit, pause, resume, remove };
}

/** Transcript search across the given channels (all when empty). */
export function useAskSearch(q: string, channelIds: number[]) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.ask.search(q, channelIds),
    queryFn: ({ pageParam, signal }) =>
      api.searchAsk({
        q,
        channelIds,
        cursor: pageParam,
        limit: ASK_SEARCH_PAGE_SIZE,
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last: Page<AskSearchHit>) =>
      last.next_cursor ?? undefined,
    enabled: q.trim().length > 0,
    // A new query keeps the last results showing until its own arrive.
    placeholderData: keepPreviousData,
  });
  const hits = useMemo(
    () => query.data?.pages.flatMap((p) => p.items) ?? NO_HITS,
    [query.data]
  );
  return { ...query, hits };
}
