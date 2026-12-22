import { useCallback, useMemo } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { ChannelFeedEntry } from "../types";
import { queryKeys } from "./keys";

/** The AI results saved for a streamed video (summary, chapters, expiry). */
export const streamAiQuery = (url: string, enabled = true) => ({
  queryKey: queryKeys.preview.ai(url),
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api.getStreamAi(url, { signal }),
  enabled: enabled && !!url,
  staleTime: 30_000,
});

export function useStreamAi(url: string, enabled: boolean) {
  return useQuery(streamAiQuery(url, enabled));
}

/**
 * Related videos for a stream: library and not-downloaded ones, marked. With
 * `wait`, nothing is asked for until the first `loadMore`.
 */
export function useStreamRelated(url: string | undefined, wait = false) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.preview.related(url ?? ""),
    queryFn: ({ pageParam, signal }) =>
      api.getStreamRelated(url ?? "", 24, pageParam, { signal }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !!url && !wait,
    staleTime: 5 * 60_000,
  });
  const items = useMemo<ChannelFeedEntry[]>(
    () => query.data?.pages.flatMap((page) => page.items) ?? [],
    [query.data]
  );
  const { hasNextPage, isFetching, fetchNextPage } = query;
  const loadMore = useCallback(() => {
    if (!isFetching) void fetchNextPage();
  }, [isFetching, fetchNextPage]);
  return {
    items,
    hasMore: query.data ? hasNextPage : !!url,
    loadingMore: isFetching,
    failed: query.isError,
    loadMore,
  };
}
