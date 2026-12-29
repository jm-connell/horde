import { useCallback, useEffect, useState } from "react";
import { useNavigationType } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import type { ChannelTab } from "../../api";
import { queryKeys } from "../../queries/keys";
import { loadFeedLayout, saveFeedLayout } from "../libraryStorage";

export type FeedSort = "recent" | "popular";
export type FeedLayout = "grid" | "list";

interface Controls {
  feedSearch: string;
  feedSort: FeedSort;
  feedOrder: "asc" | "desc";
  channelTab: ChannelTab;
}

const START: Controls = {
  feedSearch: "",
  feedSort: "recent",
  feedOrder: "desc",
  channelTab: "videos",
};

/**
 * The channel page's own search, sort and layout. They start over per
 * channel, except on Back, which shows the page as it was left (its list is
 * kept too: ChannelFeed).
 */
export function useChannelFeedControls(activeChannel: string | null) {
  const queryClient = useQueryClient();
  const wentBack = useNavigationType() === "POP";
  const open = () => ({
    channel: activeChannel,
    controls:
      (wentBack &&
        activeChannel &&
        queryClient.getQueryData<Controls>(
          queryKeys.channels.feed(activeChannel, "controls")
        )) ||
      START,
  });
  const [page, setPage] = useState(open);
  // Another channel: right away, so its list never loads for the old tab.
  if (page.channel !== activeChannel) setPage(open());
  const { channel, controls } = page;
  useEffect(() => {
    if (channel)
      queryClient.setQueryData(
        queryKeys.channels.feed(channel, "controls"),
        controls
      );
  }, [queryClient, channel, controls]);

  const change = useCallback(
    (patch: Partial<Controls>) =>
      setPage((p) => ({ ...p, controls: { ...p.controls, ...patch } })),
    []
  );
  const [feedLayout, setFeedLayoutState] = useState<FeedLayout>(loadFeedLayout);
  const setFeedLayout = useCallback((layout: FeedLayout) => {
    setFeedLayoutState(layout);
    saveFeedLayout(layout);
  }, []);

  return {
    ...controls,
    setFeedSearch: (feedSearch: string) => change({ feedSearch }),
    setFeedSort: (feedSort: FeedSort) => change({ feedSort }),
    toggleFeedOrder: () =>
      change({ feedOrder: controls.feedOrder === "desc" ? "asc" : "desc" }),
    feedLayout,
    setFeedLayout,
    setChannelTab: (channelTab: ChannelTab) => change({ channelTab }),
  };
}
