import { useCallback, useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useToast } from "../../context/ToastContext";
import {
  keepVideoLists,
  useChannels,
  useTagStats,
  useVideoList,
  type VideoFilters,
} from "../../queries/videos";
import type { ChannelStat, TagStat, Video } from "../../types";
import type { Settings } from "../../hooks/useSettings";

const NO_VIDEOS: Video[] = [];
const NO_CHANNELS: ChannelStat[] = [];
const NO_TAGS: TagStat[] = [];
const CONTINUE_WATCHING: VideoFilters = { continue_watching: true };

/**
 * The lists on the library page. Each is a query (see queries/videos): a cached
 * answer paints at once, then revalidates in the background.
 */
export function useLibraryLists(input: {
  mainFilters: VideoFilters;
  debouncedSearch: string;
  activeChannel: string | null;
  /** The Recommended tab renders its own data; skip the full-library fetches. */
  skipLibrary: boolean;
  channelSort: Settings["channelSort"];
  channelOrder: Settings["channelOrder"];
}) {
  const { mainFilters, debouncedSearch, skipLibrary } = input;
  const matchList = useVideoList(mainFilters, !skipLibrary);
  const videos = matchList.videos;
  // With a search, the rest of the library follows the matches.
  const restFilters = { ...mainFilters, q: undefined };
  const restList = useVideoList(restFilters, !skipLibrary && !!debouncedSearch);
  const otherVideos = useMemo(() => {
    if (!debouncedSearch) return NO_VIDEOS;
    const matchIds = new Set(videos.map((v) => v.id));
    return restList.videos.filter((v) => !matchIds.has(v.id));
  }, [debouncedSearch, videos, restList.videos]);
  // Shown on Recommended too, beside the streams left part-way.
  const continueList = useVideoList(CONTINUE_WATCHING);
  const continueWatching = continueList.videos;
  const queryClient = useQueryClient();
  const shown = useRef<VideoFilters[]>([]);
  shown.current = [mainFilters, restFilters, CONTINUE_WATCHING];
  useEffect(
    () => () => keepVideoLists(queryClient, shown.current),
    [queryClient]
  );
  // The page shows a failed main list itself; a side list that failed while
  // the main one loaded gets a toast instead.
  const { showError } = useToast();
  const sideFailed =
    !matchList.failed && (restList.failed || continueList.failed);
  useEffect(() => {
    if (sideFailed) {
      showError("Could not load videos.", { key: "video-list-error" });
    }
  }, [sideFailed, showError]);
  const { retry: retryMatch } = matchList;
  const { failed: restFailed, retry: retryRest } = restList;
  const { failed: continueFailed, retry: retryContinue } = continueList;
  const retry = useCallback(() => {
    retryMatch();
    if (restFailed) retryRest();
    if (continueFailed) retryContinue();
  }, [retryMatch, restFailed, retryRest, continueFailed, retryContinue]);
  const channelList = useChannels(input.channelSort, input.channelOrder);
  const tags =
    useTagStats(input.activeChannel || undefined, !skipLibrary).data ?? NO_TAGS;

  return {
    videos,
    loading: matchList.loading,
    /** The main list could not be loaded at all (not an empty library). */
    failed: matchList.failed,
    retrying: matchList.retrying,
    retry,
    /** The matches and the rest of the library are both for this search. */
    searchSettled: matchList.settled && restList.settled,
    otherVideos,
    continueWatching,
    channels: channelList.data ?? NO_CHANNELS,
    channelsLoading: channelList.isPending,
    tags,
  };
}
