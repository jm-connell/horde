import { QueryClient, type InfiniteData } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import type { Page } from "../api";
import type { Video } from "../types";
import { queryKeys } from "./keys";
import {
  prependVideoToList,
  replaceVideoInLists,
  type VideoFilters,
} from "./videos";

type Cached = InfiniteData<Page<Video>, string | null>;

const HOME: VideoFilters = { sort: "added_at", order: "desc" };
const KILN: VideoFilters = { ...HOME, channel: "Kiln" };

const video = (id: number, title = `Video ${id}`) => ({ id, title }) as Video;

/** A client whose cache holds `pages` (video ids per page) for `filters`. */
function cached(lists: [VideoFilters, number[][]][]): QueryClient {
  const client = new QueryClient();
  for (const [filters, pages] of lists) {
    client.setQueryData<Cached>(queryKeys.videos.list(filters), {
      pages: pages.map((ids, i) => ({
        items: ids.map((id) => video(id)),
        next_cursor: i < pages.length - 1 ? `page-${i + 1}` : null,
      })),
      pageParams: pages.map((_, i) => (i === 0 ? null : `page-${i}`)),
    });
  }
  return client;
}

/** The titles a cached list shows, page by page. */
function titles(client: QueryClient, filters: VideoFilters): string[][] {
  const data = client.getQueryData<Cached>(queryKeys.videos.list(filters));
  return (data?.pages ?? []).map((page) => page.items.map((v) => v.title));
}

describe("replaceVideoInLists", () => {
  it("changes the video in every cached list and page that holds it", () => {
    const client = cached([
      [HOME, [[1, 2], [3]]],
      [KILN, [[3]]],
    ]);
    replaceVideoInLists(client, video(3, "Renamed"));
    expect(titles(client, HOME)).toEqual([["Video 1", "Video 2"], ["Renamed"]]);
    expect(titles(client, KILN)).toEqual([["Renamed"]]);
  });

  it("adds nothing to a list that does not hold the video", () => {
    const client = cached([[HOME, [[1, 2]]]]);
    replaceVideoInLists(client, video(9, "Elsewhere"));
    expect(titles(client, HOME)).toEqual([["Video 1", "Video 2"]]);
  });
});

describe("prependVideoToList", () => {
  it("puts a finished download at the top of the list, ahead of the pages already loaded", () => {
    const client = cached([
      [HOME, [[1, 2], [3]]],
      [KILN, [[3]]],
    ]);
    prependVideoToList(client, HOME, video(9, "Just downloaded"));
    expect(titles(client, HOME)).toEqual([
      ["Just downloaded", "Video 1", "Video 2"],
      ["Video 3"],
    ]);
    // Only the list asked for: another filter may not match the video.
    expect(titles(client, KILN)).toEqual([["Video 3"]]);
  });

  it("does not show a video twice when a later page already has it", () => {
    const client = cached([[HOME, [[1, 2], [3]]]]);
    prependVideoToList(client, HOME, video(3));
    expect(titles(client, HOME)).toEqual([["Video 1", "Video 2"], ["Video 3"]]);
  });

  it("leaves a list that was never loaded alone, so it loads whole from the server", () => {
    const client = new QueryClient();
    prependVideoToList(client, HOME, video(9));
    expect(client.getQueryData(queryKeys.videos.list(HOME))).toBeUndefined();
  });
});
