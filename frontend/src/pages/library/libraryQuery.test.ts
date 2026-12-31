import { describe, expect, it } from "vitest";
import {
  buildVideoFilters,
  defaultSortState,
  readLibraryParams,
  sortAfterChange,
  sortAfterToggle,
  withChannel,
  withoutTabParam,
  withSearch,
} from "./libraryQuery";

describe("readLibraryParams", () => {
  it("reads the channel and tag from the address", () => {
    expect(
      readLibraryParams(new URLSearchParams("channel=Kiln&tag=craft"))
    ).toEqual({
      channel: "Kiln",
      tag: "craft",
      search: "",
      legacyFeedTab: false,
      missing: false,
    });
  });

  it("is empty on the home page", () => {
    expect(readLibraryParams(new URLSearchParams(""))).toEqual({
      channel: null,
      tag: null,
      search: "",
      legacyFeedTab: false,
      missing: false,
    });
  });

  it("reads the home page's search, not one left beside a channel", () => {
    const search = (query: string) =>
      readLibraryParams(new URLSearchParams(query)).search;
    expect(search("q=+Cedar+Notes+")).toBe("Cedar Notes");
    expect(search("channel=Kiln&q=Cedar")).toBe("");
  });

  it("flags the old feed tab only when a channel is open", () => {
    expect(
      readLibraryParams(new URLSearchParams("channel=Kiln&tab=feed"))
        .legacyFeedTab
    ).toBe(true);
    expect(
      readLibraryParams(new URLSearchParams("tab=feed")).legacyFeedTab
    ).toBe(false);
    expect(
      readLibraryParams(new URLSearchParams("channel=Kiln&tab=other"))
        .legacyFeedTab
    ).toBe(false);
  });
});

describe("withSearch", () => {
  it("sets the search and the open tag and keeps the rest", () => {
    const address = (from: string, search: string, tag: string | null) =>
      withSearch(new URLSearchParams(from), search, tag).toString();
    expect(address("", " Cedar Notes ", null)).toBe("q=Cedar+Notes");
    expect(address("tag=ambient&q=Ced", "Cedar", "craft")).toBe(
      "tag=craft&q=Cedar"
    );
    expect(address("tag=ambient&missing=1&q=Cedar", " ", null)).toBe(
      "missing=1"
    );
  });
});

describe("withoutTabParam", () => {
  it("drops the tab and keeps the rest without touching the input", () => {
    const input = new URLSearchParams("channel=Kiln&tab=feed");
    expect(withoutTabParam(input).toString()).toBe("channel=Kiln");
    expect(input.get("tab")).toBe("feed");
  });
});

describe("sort state", () => {
  it("seeds a random default and leaves others unseeded", () => {
    expect(defaultSortState("random", 7)).toEqual({
      sort: "random",
      order: "desc",
      randomSeed: 7,
    });
    expect(defaultSortState("duration", 7)).toEqual({
      sort: "duration",
      order: "desc",
      randomSeed: undefined,
    });
  });

  it("starts titles at A, as the default sort too", () => {
    expect(defaultSortState("title", 7).order).toBe("asc");
    const newest = { sort: "added_at", order: "desc" } as const;
    expect(sortAfterChange(newest, "title", 5).order).toBe("asc");
    // The next sort does not take over the direction that is only for titles.
    const titles = { sort: "title", order: "asc" } as const;
    expect(sortAfterChange(titles, "added_at", 5).order).toBe("desc");
  });

  it("keeps the direction on a change, except file size which starts descending", () => {
    const asc = { sort: "published_at", order: "asc" } as const;
    expect(sortAfterChange(asc, "duration", 5)).toEqual({
      sort: "duration",
      order: "asc",
      randomSeed: undefined,
    });
    expect(sortAfterChange(asc, "file_size", 5).order).toBe("desc");
    expect(sortAfterChange(asc, "random", 5).randomSeed).toBe(5);
  });

  it("flips the direction, and reshuffles instead for a random sort", () => {
    expect(sortAfterToggle({ sort: "title", order: "desc" }, 1)).toEqual({
      sort: "title",
      order: "asc",
    });
    expect(
      sortAfterToggle({ sort: "random", order: "desc", randomSeed: 1 }, 9)
    ).toEqual({ sort: "random", order: "desc", randomSeed: 9 });
  });
});

describe("buildVideoFilters", () => {
  it("leaves out empty filters", () => {
    expect(
      buildVideoFilters({
        search: "",
        channel: null,
        tag: null,
        missing: false,
        sort: "title",
        order: "asc",
        randomSeed: 3,
      })
    ).toEqual({
      q: undefined,
      channel: undefined,
      tag: undefined,
      missing: undefined,
      sort: "title",
      order: "asc",
      seed: undefined,
    });
  });

  it("passes the seed only for a random sort", () => {
    const base = {
      search: "kiln",
      channel: "Kiln",
      tag: "craft",
      missing: false,
      order: "desc" as const,
      randomSeed: 3,
    };
    expect(buildVideoFilters({ ...base, sort: "random" })).toMatchObject({
      q: "kiln",
      channel: "Kiln",
      tag: "craft",
      seed: 3,
    });
    expect(buildVideoFilters({ ...base, sort: "title" }).seed).toBeUndefined();
  });
});

describe("withChannel", () => {
  const at = (search: string, channel: string | null) =>
    withChannel(new URLSearchParams(search), channel)?.toString();

  it("opens, changes and closes the channel in the address", () => {
    expect(at("", "Kiln")).toBe("channel=Kiln");
    expect(at("channel=Kiln", "Northwind & Co")).toBe(
      "channel=Northwind+%26+Co"
    );
    expect(at("channel=Kiln", null)).toBe("");
    expect(at("tag=craft&missing=1", "Kiln")).toBe("missing=1&channel=Kiln");
  });

  it("is no navigation when the address already says so", () => {
    expect(at("channel=Kiln", "Kiln")).toBeUndefined();
    expect(at("tag=craft", null)).toBeUndefined();
  });
});
