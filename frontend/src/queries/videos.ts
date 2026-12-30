import { useCallback, useEffect, useMemo } from "react";
import {
  hashKey,
  infiniteQueryOptions,
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  type InfiniteData,
  type QueryClient,
} from "@tanstack/react-query";
import { PAGE_SIZE, api, type LibraryQuery, type Page } from "../api";
import { useToast } from "../context/ToastContext";
import type { Video } from "../types";
import { queryKeys } from "./keys";

/** What selects a list of videos; part of the query key. */
export type VideoFilters = Omit<LibraryQuery, "signal">;

const NO_VIDEOS: Video[] = [];

/**
 * A video list over the cursor API. Every page is a request of its own, so a
 * failure part-way leaves the pages already loaded in place, and a refetch
 * replaces the list only once all of its pages have arrived (no flicker).
 *
 * `staleTime: 0`: a list is shown from the cache at once but always revalidated
 * on mount, so edits made on another page show up.
 */
export const videoListOptions = (filters: VideoFilters) =>
  infiniteQueryOptions({
    queryKey: queryKeys.videos.list(filters),
    queryFn: ({ pageParam, signal }) =>
      api.listVideosPage({
        ...filters,
        limit: PAGE_SIZE,
        cursor: pageParam,
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last: Page<Video>) => last.next_cursor ?? undefined,
    staleTime: 0,
    gcTime: 10 * 60_000,
  });

type VideoPages = InfiniteData<Page<Video>, string | null>;

/**
 * Hold on to the lists of a page that is being left, for Back from a video that
 * outlasts them in the cache. Only the last page's: each may be a whole library.
 */
export function keepVideoLists(queryClient: QueryClient, on: VideoFilters[]) {
  queryClient.setQueryData(
    queryKeys.videos.left,
    on.map((filters) => {
      const { queryKey } = videoListOptions(filters);
      return [hashKey(queryKey), queryClient.getQueryData(queryKey)] as const;
    })
  );
}

export interface VideoList {
  videos: Video[];
  /** Nothing to show yet and a request is in flight. */
  loading: boolean;
  /** Pages after the first failed to load; `videos` holds what did load. */
  partial: boolean;
  /**
   * Nothing could be loaded at all. Not announced here: the consumer shows it
   * (an empty list would read as an empty library).
   */
  failed: boolean;
  /** A retry of a failed load is in flight. */
  retrying: boolean;
  /** Load the list again after a failure. */
  retry: () => void;
  /** Every page of these filters is loaded (not the previous filters' rows). */
  settled: boolean;
}

/**
 * Load a whole list, first page first: the screen paints page one and the rest
 * streams in behind it. The previous list stays up while a new filter loads.
 */
export function useVideoList(filters: VideoFilters, enabled = true): VideoList {
  const queryClient = useQueryClient();
  const options = videoListOptions(filters);
  const query = useInfiniteQuery({
    ...options,
    enabled,
    // Gone from the cache since (see keepVideoLists): shown while it loads.
    initialData: () =>
      queryClient
        .getQueryData<[string, VideoPages | undefined][]>(queryKeys.videos.left)
        ?.find(([hash]) => hash === hashKey(options.queryKey))?.[1],
    initialDataUpdatedAt: 0,
    placeholderData: keepPreviousData,
  });
  const { hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } =
    query;
  useEffect(() => {
    if (enabled && hasNextPage && !isFetching && !isFetchNextPageError) {
      void fetchNextPage();
    }
  }, [enabled, hasNextPage, isFetching, isFetchNextPageError, fetchNextPage]);

  const videos = useMemo(() => {
    if (!query.data) return NO_VIDEOS;
    // A video can move across a page boundary while the pages load.
    const seen = new Set<number>();
    return query.data.pages
      .flatMap((p) => p.items)
      .filter((v) => !seen.has(v.id) && !!seen.add(v.id));
  }, [query.data]);

  const { showError } = useToast();
  const failed = enabled && query.isLoadingError;
  const partial = isFetchNextPageError;
  useEffect(() => {
    if (partial) {
      showError(
        "Some videos could not be loaded. Showing the ones that did; reload to try again.",
        { key: "video-list-error" }
      );
    }
  }, [partial, showError]);
  const { refetch } = query;
  const retry = useCallback(() => void refetch(), [refetch]);

  const settled =
    !enabled ||
    failed ||
    partial ||
    (query.isSuccess && !query.isPlaceholderData && !hasNextPage);
  return {
    videos,
    loading: enabled && query.isPending,
    partial,
    failed,
    retrying: failed && query.isFetching,
    retry,
    settled,
  };
}

/** Change a video wherever the cached lists hold it (rows that match a filter stay). */
export function replaceVideoInLists(
  queryClient: QueryClient,
  video: Video
): void {
  queryClient.setQueriesData<InfiniteData<Page<Video>, string | null>>(
    { queryKey: queryKeys.videos.lists },
    (data) =>
      data && {
        ...data,
        pages: data.pages.map((page) =>
          page.items.some((v) => v.id === video.id)
            ? {
                ...page,
                items: page.items.map((v) => (v.id === video.id ? video : v)),
              }
            : page
        ),
      }
  );
}

/** Put a freshly finished video at the top of one list. */
export function prependVideoToList(
  queryClient: QueryClient,
  filters: VideoFilters,
  video: Video
): void {
  queryClient.setQueryData<InfiniteData<Page<Video>, string | null>>(
    queryKeys.videos.list(filters),
    (data) => {
      if (!data || data.pages.length === 0) return data;
      if (data.pages.some((p) => p.items.some((v) => v.id === video.id))) {
        return data;
      }
      const [first, ...rest] = data.pages;
      return {
        ...data,
        pages: [{ ...first, items: [video, ...first.items] }, ...rest],
      };
    }
  );
}

export function useChannels(
  sort: string | undefined,
  order: string | undefined
) {
  return useQuery({
    queryKey: queryKeys.channels.list(sort, order),
    queryFn: ({ signal }) => api.listChannels({ sort, order, signal }),
    staleTime: 0,
    placeholderData: keepPreviousData,
  });
}

export function useTagStats(channel: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.tags.stats(channel),
    queryFn: ({ signal }) => api.tagStats(channel, { signal }),
    enabled,
    staleTime: 0,
    placeholderData: keepPreviousData,
  });
}

/**
 * One video. `gcTime: 0` and an infinite `staleTime`: the Watch page reads it
 * once per visit (resume position, handoff to the player) and a copy kept from
 * an earlier visit would carry an old position.
 */
export const videoDetailQuery = (id: number) => ({
  queryKey: queryKeys.videos.detail(id),
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api.getVideo(id, { signal }),
  gcTime: 0,
  staleTime: Infinity,
});

const RELATED_PAGE = 8;

/** The downloads of "More like this", eight at a time, up to `most`. */
export function useRelatedVideos(videoId: number | undefined, most: number) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.videos.related(videoId ?? 0),
    queryFn: ({ pageParam, signal }) =>
      api.getRelatedVideos(videoId ?? 0, RELATED_PAGE, pageParam, { signal }),
    initialPageParam: 0,
    getNextPageParam: (last, all) => {
      const total = all.reduce((n, page) => n + page.length, 0);
      return last.length >= RELATED_PAGE && total < most ? total : undefined;
    },
    // A video saved only to this device (a negative id) is not on the server.
    enabled: videoId != null && videoId > 0,
  });
  const videos = useMemo(() => {
    const seen = new Set<number>();
    const out: Video[] = [];
    for (const page of query.data?.pages ?? []) {
      for (const v of page) {
        if (!seen.has(v.id)) {
          seen.add(v.id);
          out.push(v);
        }
      }
    }
    return out;
  }, [query.data]);
  const { hasNextPage, isLoadingError, isFetchingNextPage, fetchNextPage } =
    query;
  const loadMore = useCallback(() => {
    // Also the first page again, when that is what failed.
    if ((hasNextPage || isLoadingError) && !isFetchingNextPage) {
      void fetchNextPage();
    }
  }, [hasNextPage, isLoadingError, isFetchingNextPage, fetchNextPage]);
  return {
    videos,
    loading: query.isPending,
    /** Every download there is to list is in `videos`. */
    complete: !!query.data && !hasNextPage,
    loadingMore: isFetchingNextPage,
    failed: query.isFetchNextPageError || isLoadingError,
    loadMore,
  };
}
