import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useNavigationType } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import {
  appendUnseenFeedEntries,
  excludeKnownYoutubeIds,
} from "../../components/channelFeedYoutubeSearch";
import { useDownloads } from "../../context/DownloadContext";
import { useSearch } from "../../context/SearchContext";
import { useToast } from "../../context/ToastContext";
import { extractYouTubeId } from "../../hooks/useSponsorBlock";
import { queryKeys } from "../../queries/keys";
import type { ChannelFeedEntry, Video } from "../../types";
import { YOUTUBE_SEARCH_PAGE_SIZE } from "../libraryCatalogProgress";
import { useSettings } from "../../hooks/useSettings";

/** One empty list: clearing it at each letter must not draw the results again. */
const NO_ENTRIES: ChannelFeedEntry[] = [];

/** What YouTube had answered for a search. */
interface FoundOnYoutube {
  entries: ChannelFeedEntry[];
  hasMore: boolean;
  /** Where the next page starts. */
  offset: number;
}

/**
 * Results beyond the library for a home-page search: videos from indexed
 * channels that can be streamed, and (when switched on) a live YouTube search.
 */
export function useGlobalSearch(input: {
  debouncedSearch: string;
  activeChannel: string | null;
  /** Changes when the library is refreshed, to search again. */
  refreshKey: number;
  videos: Video[];
  otherVideos: Video[];
}) {
  const { debouncedSearch, activeChannel, refreshKey, videos, otherVideos } =
    input;
  const { search, committedQuery, youtubeVideoSearch, setYoutubeVideoSearch } =
    useSearch();
  const { showToast } = useToast();
  const { submitDownload } = useDownloads();
  const [settings] = useSettings();

  const [streamResults, setStreamResults] = useState<ChannelFeedEntry[]>([]);
  const [streamLoading, setStreamLoading] = useState(false);
  /** The query `streamResults` answer ("" when none). */
  const [streamResultsFor, setStreamResultsFor] = useState("");
  const [streamDownloading, setStreamDownloading] = useState<Set<string>>(
    () => new Set()
  );
  const [youtubeResults, setYoutubeResults] =
    useState<ChannelFeedEntry[]>(NO_ENTRIES);
  const [youtubeLoading, setYoutubeLoading] = useState(false);
  const [youtubeHasMore, setYoutubeHasMore] = useState(false);
  const [youtubeLoadingMore, setYoutubeLoadingMore] = useState(false);
  const youtubeMoreAcRef = useRef<AbortController | null>(null);
  const youtubeFetchOffsetRef = useRef(0);
  const [youtubeQuery, setYoutubeQuery] = useState("");
  /** The query `youtubeResults` answer ("" while none has answered). */
  const [youtubeResultsFor, setYoutubeResultsFor] = useState("");

  // Back to a search shows what it had found at once, before the browser goes
  // to where the page was (so layout effects), and asks YouTube nothing.
  const queryClient = useQueryClient();
  const wentBackTo = useRef<string | null>(null);
  wentBackTo.current = useNavigationType() === "POP" ? debouncedSearch : null;
  const foundBefore = useCallback(
    <T>(q: string, source: "stream" | "youtube") =>
      wentBackTo.current === q
        ? queryClient.getQueryData<T>(queryKeys.search.found(q, source))
        : undefined,
    [queryClient]
  );
  useLayoutEffect(() => {
    // (Not a search that failed.)
    if (youtubeResultsFor && youtubeResults !== NO_ENTRIES)
      queryClient.setQueryData<FoundOnYoutube>(
        queryKeys.search.found(youtubeResultsFor, "youtube"),
        {
          entries: youtubeResults,
          hasMore: youtubeHasMore,
          offset: youtubeFetchOffsetRef.current,
        }
      );
  }, [queryClient, youtubeResultsFor, youtubeResults, youtubeHasMore]);

  useLayoutEffect(() => {
    const trimmed = search.trim();
    if (committedQuery === trimmed || foundBefore(trimmed, "youtube")) {
      setYoutubeQuery(trimmed);
      return;
    }
    const id = setTimeout(() => setYoutubeQuery(trimmed), 800);
    return () => clearTimeout(id);
  }, [search, committedQuery, foundBefore]);

  // Global catalog search (home search only — channel pages use feed search).
  useLayoutEffect(() => {
    if (!debouncedSearch || activeChannel) {
      setStreamResults([]);
      setStreamResultsFor("");
      setStreamLoading(false);
      return;
    }
    let cancelled = false;
    const found = foundBefore<ChannelFeedEntry[]>(debouncedSearch, "stream");
    if (found) {
      setStreamResults(found);
      setStreamResultsFor(debouncedSearch);
    }
    setStreamLoading(!found);
    api
      .searchChannelCatalog({ q: debouncedSearch, limit: 40 })
      .then((page) => {
        if (cancelled) return;
        queryClient.setQueryData(
          queryKeys.search.found(debouncedSearch, "stream"),
          page.entries
        );
        setStreamResults(page.entries ?? []);
        setStreamResultsFor(debouncedSearch);
      })
      .catch(() => {
        if (cancelled) return;
        setStreamResults([]);
        setStreamResultsFor(debouncedSearch);
      })
      .finally(() => {
        if (!cancelled) setStreamLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [debouncedSearch, activeChannel, refreshKey, foundBefore, queryClient]);

  useLayoutEffect(() => {
    youtubeMoreAcRef.current?.abort();
    youtubeMoreAcRef.current = null;
    const q = youtubeQuery.trim();
    const live =
      youtubeVideoSearch &&
      !activeChannel &&
      q.length >= 2 &&
      q === search.trim();
    if (!live) {
      setYoutubeResults(NO_ENTRIES);
      setYoutubeResultsFor("");
      setYoutubeHasMore(false);
      setYoutubeLoading(false);
      setYoutubeLoadingMore(false);
      youtubeFetchOffsetRef.current = 0;
      return;
    }
    const found = foundBefore<FoundOnYoutube>(q, "youtube");
    setYoutubeResults(found?.entries ?? NO_ENTRIES);
    setYoutubeResultsFor(found ? q : "");
    setYoutubeHasMore(found?.hasMore ?? false);
    setYoutubeLoading(!found);
    setYoutubeLoadingMore(false);
    youtubeFetchOffsetRef.current = found?.offset ?? 0;
    if (found) return;
    const ac = new AbortController();
    api
      .searchYoutubeVideos({
        q,
        limit: YOUTUBE_SEARCH_PAGE_SIZE,
        signal: ac.signal,
      })
      .then((page) => {
        if (page.youtube_video_search_effective === false) {
          setYoutubeVideoSearch(false);
          setYoutubeResults(NO_ENTRIES);
          setYoutubeHasMore(false);
          return;
        }
        setYoutubeResults(page.entries ?? []);
        setYoutubeResultsFor(q);
        setYoutubeHasMore(Boolean(page.has_more));
        youtubeFetchOffsetRef.current = YOUTUBE_SEARCH_PAGE_SIZE;
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setYoutubeResults(NO_ENTRIES);
        setYoutubeResultsFor(q);
        setYoutubeHasMore(false);
      })
      .finally(() => {
        if (!ac.signal.aborted) setYoutubeLoading(false);
      });
    return () => {
      ac.abort();
      youtubeMoreAcRef.current?.abort();
    };
  }, [
    youtubeQuery,
    search,
    youtubeVideoSearch,
    setYoutubeVideoSearch,
    activeChannel,
    refreshKey,
    foundBefore,
  ]);

  const loadMoreYoutube = useCallback(() => {
    const q = youtubeQuery.trim();
    if (
      !youtubeVideoSearch ||
      activeChannel ||
      q.length < 2 ||
      q !== search.trim() ||
      youtubeLoading ||
      youtubeLoadingMore ||
      !youtubeHasMore
    ) {
      return;
    }
    youtubeMoreAcRef.current?.abort();
    const ac = new AbortController();
    youtubeMoreAcRef.current = ac;
    const offset = youtubeFetchOffsetRef.current;
    setYoutubeLoadingMore(true);
    api
      .searchYoutubeVideos({
        q,
        limit: YOUTUBE_SEARCH_PAGE_SIZE,
        offset,
        signal: ac.signal,
      })
      .then((page) => {
        const incoming = page.entries ?? [];
        setYoutubeResults((prev) => appendUnseenFeedEntries(prev, incoming));
        setYoutubeHasMore(Boolean(page.has_more));
        youtubeFetchOffsetRef.current = offset + YOUTUBE_SEARCH_PAGE_SIZE;
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setYoutubeHasMore(false);
      })
      .finally(() => {
        if (!ac.signal.aborted) setYoutubeLoadingMore(false);
      });
  }, [
    youtubeQuery,
    search,
    youtubeVideoSearch,
    activeChannel,
    youtubeLoading,
    youtubeLoadingMore,
    youtubeHasMore,
  ]);

  // YouTube hits that are already in the library or in the stream list are shown there.
  const youtubeVisible = useMemo(
    () =>
      excludeKnownYoutubeIds(youtubeResults, [
        ...streamResults.map((e) => e.id),
        ...videos.map((v) => extractYouTubeId(v.source_url, v.file_path)),
        ...otherVideos.map((v) => extractYouTubeId(v.source_url, v.file_path)),
      ]),
    [youtubeResults, streamResults, videos, otherVideos]
  );

  const queueRemoteDownload = (entry: ChannelFeedEntry) => {
    if (!entry.url || streamDownloading.has(entry.url)) return;
    const channelName = entry.channel || "Unknown channel";
    setStreamDownloading((prev) => new Set(prev).add(entry.url));
    void submitDownload(entry.url, settings.defaultDownloadPreset, {
      title: entry.title ?? undefined,
      channel: channelName,
    })
      .then(() => showToast("Download queued"))
      .catch((err: unknown) =>
        showToast(
          err instanceof Error ? err.message : "Could not start download"
        )
      )
      .finally(() => {
        setStreamDownloading((prev) => {
          const next = new Set(prev);
          next.delete(entry.url);
          return next;
        });
      });
  };

  return {
    streamResults,
    streamResultsFor,
    streamLoading,
    streamDownloading,
    youtubeQuery,
    youtubeResultsFor,
    youtubeVisible,
    youtubeLoading,
    youtubeHasMore,
    youtubeLoadingMore,
    loadMoreYoutube,
    queueRemoteDownload,
  };
}
