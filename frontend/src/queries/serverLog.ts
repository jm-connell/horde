import { useCallback, useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { ServerLogEntry, ServerLogLevel } from "../types";
import { queryKeys } from "./keys";

export interface ServerLogFilters {
  level: ServerLogLevel;
  q: string;
  requestId: string | null;
  jobId: string | null;
}

const PAGE = 300;
/** How often a followed log asks for what was logged since. */
export const SERVER_LOG_FOLLOW_MS = 2_000;
/** Pages one follow read takes at most; more than that starts over instead. */
const MAX_FOLLOW_PAGES = 5;

interface NewLines {
  items: ServerLogEntry[];
  /** Where the next read starts (`after`). */
  latest: number;
  /**
   * The read could not reach back to `after` (more lines than it takes, after
   * a while in the background) or the numbering started over (the log folder
   * was emptied): the list would have a hole, so it starts over.
   */
  gap: boolean;
}

async function readNewLines(
  filters: ServerLogFilters,
  after: number,
  signal: AbortSignal
): Promise<NewLines> {
  const items: ServerLogEntry[] = [];
  let cursor: string | null = null;
  let latest = after;
  for (let read = 0; read < MAX_FOLLOW_PAGES; read++) {
    const page = await api.serverLog(
      { ...filters, after, cursor, limit: PAGE },
      { signal }
    );
    if (read === 0) {
      if (page.latest_seq < after)
        return { items: [], latest: after, gap: true };
      latest = page.latest_seq;
    }
    items.push(...page.items);
    cursor = page.next_cursor ?? null;
    if (!cursor) return { items, latest, gap: false };
  }
  return { items: [], latest: after, gap: true };
}

/**
 * The server log, newest line first: what was there when the page opened (or
 * the filters changed), `loadOlder` reading further back, and, while `follow`
 * is on, what is logged since, added on top every couple of seconds.
 * `restart` reads the newest lines again and drops the rest.
 */
export function useServerLog(filters: ServerLogFilters, follow: boolean) {
  const { level, q, requestId, jobId } = filters;
  const filterKey = JSON.stringify([level, q, requestId, jobId]);
  const pages = useInfiniteQuery({
    queryKey: queryKeys.system.serverLog(filterKey),
    queryFn: ({ pageParam, signal }) =>
      api.serverLog(
        { level, q, requestId, jobId, cursor: pageParam, limit: PAGE },
        { signal }
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
    // A snapshot: new lines come from the follow query below, so refetching it
    // would only shuffle what is on screen.
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });

  // Lines logged after the snapshot, newest first, and where to read next.
  // Keyed by the snapshot, so new filters or a restart start over.
  const first = pages.data?.pages[0];
  const base = first ? `${filterKey}|${first.latest_seq}` : null;
  const [fresh, setFresh] = useState<{
    base: string | null;
    after: number;
    items: ServerLogEntry[];
  }>({ base: null, after: 0, items: [] });
  if (fresh.base !== base) {
    setFresh({ base, after: first?.latest_seq ?? 0, items: [] });
  }
  const after = fresh.base === base ? fresh.after : (first?.latest_seq ?? 0);

  const tail = useQuery({
    queryKey: queryKeys.system.serverLogTail(filterKey, after),
    queryFn: ({ signal }) =>
      readNewLines({ level, q, requestId, jobId }, after, signal),
    enabled: follow && base !== null,
    // Each read moves `after` (a new key); wait a full interval before it.
    initialData: { items: [], latest: after, gap: false },
    initialDataUpdatedAt: () => Date.now(),
    staleTime: SERVER_LOG_FOLLOW_MS,
    refetchInterval: SERVER_LOG_FOLLOW_MS,
    gcTime: 0,
  });

  const read = tail.data;
  const { refetch } = pages;
  // While a restart is under way, asking again joins it instead of cancelling it.
  const restart = useCallback(
    () => void refetch({ cancelRefetch: false }),
    [refetch]
  );
  useEffect(() => {
    if (read.gap) {
      restart();
      return;
    }
    if (read.latest <= after) return;
    setFresh((prev) =>
      prev.base === base && prev.after === after
        ? { base, after: read.latest, items: [...read.items, ...prev.items] }
        : prev
    );
  }, [read, after, base, restart]);

  const older = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const added = fresh.base === base ? fresh.items : [];
  return {
    lines: added.length ? [...added, ...older] : older,
    /** Lines added since the snapshot. */
    added: added.length,
    isLoading: pages.isPending,
    error: pages.error ?? tail.error,
    hasOlder: pages.hasNextPage,
    loadingOlder: pages.isFetchingNextPage,
    loadOlder: () => void pages.fetchNextPage(),
    restart,
  };
}
