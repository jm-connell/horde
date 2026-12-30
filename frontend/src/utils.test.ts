import { afterEach, describe, expect, it, vi } from "vitest";
import {
  dedupeSubtitleTracks,
  effectiveSourceUrl,
  formatSize,
  safeHref,
  formatTimestamp,
  formatUsdCost,
  formatOpenRouterPerMillion,
  formatResolution,
  formatViewCount,
  formatCompactCount,
  formatLikeRatio,
  joinDotList,
  downloadProgressPercent,
  downloadProcessingLabel,
  formatDate,
  formatPublishedAt,
  formatRelative,
  parseApiDate,
  publishedAtTitle,
  parseChapters,
  chaptersFromApi,
  resolveLibraryChapters,
  stripChapterLines,
  watchProcessingLabel,
  youtubeListThumbnailUrl,
  youtubeVideoIdFromUrl,
  moveItem,
} from "./utils";

describe("formatTimestamp", () => {
  it("formats mm:ss and hh:mm:ss", () => {
    expect(formatTimestamp(65)).toBe("1:05");
    expect(formatTimestamp(3661)).toBe("1:01:01");
  });
});

describe("formatSize / formatUsdCost / formatResolution", () => {
  it("formats sizes", () => {
    expect(formatSize(null)).toBe("");
    expect(formatSize(512)).toBe("512 B");
    expect(formatSize(1536)).toBe("1.5 KB");
  });
  it("formats costs", () => {
    expect(formatUsdCost(null)).toBe("");
    expect(formatUsdCost(0)).toBe("$0");
    expect(formatUsdCost(0.00001)).toBe("<$0.0001");
    expect(formatUsdCost(0.5)).toBe("$0.500");
  });
  it("formats OpenRouter per-million list prices", () => {
    expect(formatOpenRouterPerMillion(null, null)).toBe("");
    expect(formatOpenRouterPerMillion(0, 0)).toBe("Free");
    expect(formatOpenRouterPerMillion(0.1, 0.4)).toBe("$0.10 / $0.40");
    expect(formatOpenRouterPerMillion(0.03, 0.13)).toBe("$0.03 / $0.13");
    expect(formatOpenRouterPerMillion(0.003, 0)).toBe("$0.003 / $0");
  });
  it("formats resolution", () => {
    expect(formatResolution(2160)).toBe("4K");
    expect(formatResolution(1080)).toBe("1080p");
    expect(formatResolution(null)).toBe("");
  });
});

describe("downloadProgressPercent", () => {
  it("uses downloaded/total when both are present", () => {
    expect(downloadProgressPercent(100, 23_000_000, 345_000_000)).toBe(7);
    expect(downloadProgressPercent(0, 0, 345_000_000)).toBe(0);
    expect(downloadProgressPercent(50, 345_000_000, 345_000_000)).toBe(100);
  });
  it("falls back to the progress field without a total", () => {
    expect(downloadProgressPercent(42)).toBe(42);
    expect(downloadProgressPercent(42, 23_000_000, undefined)).toBe(42);
    expect(downloadProgressPercent(undefined)).toBe(0);
  });
});

describe("watchProcessingLabel", () => {
  it("joins in-flight summary and preview work", () => {
    expect(watchProcessingLabel({})).toBeNull();
    expect(watchProcessingLabel({ processing_summary: true })).toBe("summary");
    expect(watchProcessingLabel({ processing_chapters: true })).toBe(
      "chapters"
    );
    expect(watchProcessingLabel({ processing_sprites: true })).toBe("previews");
    expect(
      watchProcessingLabel({
        processing_summary: true,
        processing_sprites: true,
      })
    ).toBe("summary, previews");
  });
});

describe("downloadProcessingLabel", () => {
  it("names post-download stages", () => {
    expect(downloadProcessingLabel()).toBe("Processing…");
    expect(downloadProcessingLabel(null)).toBe("Processing…");
    expect(downloadProcessingLabel("unknown")).toBe("Processing…");
    expect(downloadProcessingLabel("merging")).toBe("Merging…");
  });
});

describe("chapters", () => {
  const desc = "Intro\n0:00 Start\n1:00 Middle\n2:30 End\n";
  it("parses ascending chapters", () => {
    const chapters = parseChapters(desc);
    expect(chapters).toHaveLength(3);
    expect(chapters[0]).toEqual({ startSec: 0, title: "Start" });
  });
  it("reads hours, separators and a title in brackets", () => {
    expect(
      parseChapters("0:00 - Intro\n59:30 | Middle\n1:02:03 (Deep dive)")
    ).toEqual([
      { startSec: 0, title: "Intro" },
      { startSec: 3570, title: "Middle" },
      { startSec: 3723, title: "Deep dive" },
    ]);
  });
  it("takes a lone timestamp line for no chapters", () => {
    expect(parseChapters("Best part is at 4:20 honestly\nThanks")).toEqual([]);
    expect(parseChapters("0:00 Start")).toEqual([]);
    expect(parseChapters(null)).toEqual([]);
  });
  it("takes timestamps that do not go forward for no chapters", () => {
    expect(parseChapters("0:00 Start\n2:00 Later\n1:00 Earlier")).toEqual([]);
    expect(parseChapters("0:00 Start\n1:00 Once\n1:00 Twice")).toEqual([]);
  });
  it("strips chapter lines", () => {
    expect(stripChapterLines(desc)).toContain("Intro");
    expect(stripChapterLines(desc)).not.toContain("0:00");
  });
  it("maps API chapters and prefers them over description", () => {
    const fromApi = chaptersFromApi([
      { start_sec: 0, title: "Open" },
      { start_sec: 90, title: "Close" },
    ]);
    expect(fromApi).toEqual([
      { startSec: 0, title: "Open" },
      { startSec: 90, title: "Close" },
    ]);
    const resolved = resolveLibraryChapters({
      description: desc,
      chapters: [
        { start_sec: 0, title: "API" },
        { start_sec: 40, title: "Next" },
      ],
    });
    expect(resolved[0].title).toBe("API");
  });
});

describe("misc helpers", () => {
  it("dedupes subtitle tracks by base lang", () => {
    const out = dedupeSubtitleTracks([
      { lang: "en-US" },
      { lang: "en" },
      { lang: "es" },
    ]);
    expect(out.map((t) => t.lang).sort()).toEqual(["en", "es"]);
  });
  it("parses timezone-less API dates as UTC", () => {
    const d = parseApiDate("2024-01-15T12:00:00");
    expect(d.toISOString()).toBe("2024-01-15T12:00:00.000Z");
  });
  it("shows YouTube-style labels instead of invented calendar days", () => {
    expect(formatPublishedAt("2014-01-01T00:00:00Z", "12 years ago")).toBe(
      "12 years ago"
    );
    expect(formatPublishedAt("2013-01-01T00:00:00Z", "2013")).toBe("2013");
    expect(formatPublishedAt("2013-09-01T00:00:00Z", "Sep 2013")).toBe(
      "Sep 2013"
    );
    expect(formatPublishedAt("3 years ago")).toBe("3 years ago");
    expect(formatDate("2024-09-01T00:00:00Z")).toMatch(/2024/);
  });
  describe("relative posted dates", () => {
    afterEach(() => {
      vi.useRealTimers();
    });
    const NOW = new Date("2026-12-17T12:00:00Z");
    const ago = (sec: number) =>
      new Date(NOW.getTime() - sec * 1000).toISOString();

    it("formats timestamps as relative time", () => {
      vi.useFakeTimers();
      vi.setSystemTime(NOW);
      expect(formatRelative(null)).toBe("");
      expect(formatRelative("not a date")).toBe("");
      expect(formatRelative(ago(30))).toBe("just now");
      expect(formatRelative(ago(5 * 60))).toBe("5m ago");
      expect(formatRelative(ago(3 * 3600))).toBe("3h ago");
      expect(formatRelative(ago(2 * 86400))).toBe("2d ago");
      expect(formatRelative(ago(65 * 86400))).toBe("2mo ago");
      expect(formatRelative("2024-05-14T12:00:00Z")).toBe("2y ago");
    });
    it("turns a full publish date into relative time, with the date as its tooltip", () => {
      vi.useFakeTimers();
      vi.setSystemTime(NOW);
      expect(formatPublishedAt(ago(3 * 3600))).toBe("3h ago");
      expect(formatPublishedAt("2024-05-14T12:00:00Z")).toBe("2y ago");
      expect(publishedAtTitle("2024-05-14T12:00:00Z")).toBe(
        formatDate("2024-05-14T12:00:00Z")
      );
      // YouTube's own wording or a bare year has no day to show.
      expect(publishedAtTitle("2014-01-01T00:00:00Z", "12 years ago")).toBe("");
      expect(publishedAtTitle("2013")).toBe("");
      expect(publishedAtTitle("Sep 2013")).toBe("");
      expect(publishedAtTitle("3 years ago")).toBe("");
      expect(publishedAtTitle(null)).toBe("");
    });
  });
  it("formats view count and like ratio", () => {
    expect(formatViewCount(42)).toBe("42 views");
    expect(formatViewCount(1500)).toBe("1.5K views");
    expect(formatViewCount(23_000)).toBe("23K views");
    expect(formatViewCount(132_000)).toBe("132K views");
    expect(formatViewCount(1_000_000)).toBe("1M views");
    expect(formatViewCount(1_500_000)).toBe("1.5M views");
    expect(formatCompactCount(23_000)).toBe("23K");
    expect(formatLikeRatio(92, 8)).toBe("92% liked");
    expect(
      joinDotList(["Sep 5, 2026", "83K views", "99% liked", "", null])
    ).toBe("Sep 5, 2026 · 83K views · 99% liked");
  });
  it("effectiveSourceUrl falls back to path id", () => {
    expect(
      effectiveSourceUrl({
        source_url: null,
        file_path: "Chan/2024/Title [dQw4w9WgXcQ].mp4",
      })
    ).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
  });
});

describe("formatRelative", () => {
  const NOW = Date.parse("2026-10-23T12:00:00Z");
  const SEC = 1000;
  const MIN = 60 * SEC;
  const HOUR = 60 * MIN;
  const DAY = 24 * HOUR;
  const ago = (ms: number) => new Date(NOW - ms).toISOString();

  afterEach(() => vi.restoreAllMocks());

  it("steps from minutes to years at each boundary", () => {
    vi.spyOn(Date, "now").mockReturnValue(NOW);
    expect(formatRelative(ago(59 * SEC))).toBe("just now");
    expect(formatRelative(ago(MIN))).toBe("1m ago");
    expect(formatRelative(ago(HOUR - SEC))).toBe("59m ago");
    expect(formatRelative(ago(HOUR))).toBe("1h ago");
    expect(formatRelative(ago(DAY - SEC))).toBe("23h ago");
    expect(formatRelative(ago(DAY))).toBe("1d ago");
    expect(formatRelative(ago(30 * DAY - SEC))).toBe("29d ago");
    expect(formatRelative(ago(30 * DAY))).toBe("1mo ago");
    expect(formatRelative(ago(365 * DAY))).toBe("11mo ago");
    expect(formatRelative(ago(366 * DAY))).toBe("1y ago");
    expect(formatRelative("2005-04-24T03:31:52Z")).toBe("21y ago");
    expect(formatRelative(ago(800 * DAY))).toBe("2y ago");
  });

  it("reads a timestamp without a zone as UTC", () => {
    vi.spyOn(Date, "now").mockReturnValue(NOW);
    expect(formatRelative("2026-10-23T09:00:00")).toBe("3h ago");
  });

  it("is empty without a usable date, and just now for one ahead of the clock", () => {
    vi.spyOn(Date, "now").mockReturnValue(NOW);
    expect(formatRelative(null)).toBe("");
    expect(formatRelative("")).toBe("");
    expect(formatRelative("not a date")).toBe("");
    expect(formatRelative(ago(-5 * MIN))).toBe("just now");
  });
});

describe("youtubeListThumbnailUrl", () => {
  it("uses mqdefault for YouTube ids even when a maxres URL is provided", () => {
    expect(
      youtubeListThumbnailUrl(
        "dQw4w9WgXcQ",
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
      )
    ).toBe("https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg");
  });

  it("rewrites vi_webp maxres URLs", () => {
    expect(
      youtubeListThumbnailUrl(
        null,
        "https://i.ytimg.com/vi_webp/pgW-BapPWHM/maxresdefault.webp"
      )
    ).toBe("https://i.ytimg.com/vi/pgW-BapPWHM/mqdefault.jpg");
  });

  it("rewrites a maxres ytimg URL when no id is passed", () => {
    expect(
      youtubeListThumbnailUrl(
        null,
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
      )
    ).toBe("https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg");
  });

  it("rewrites a watch URL to mqdefault", () => {
    expect(
      youtubeListThumbnailUrl(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
      )
    ).toBe("https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg");
  });

  it("falls back to the provided URL when id is not a YouTube video id", () => {
    expect(
      youtubeListThumbnailUrl(
        "not-a-youtube-id",
        "https://cdn.example/thumb.jpg"
      )
    ).toBe("https://cdn.example/thumb.jpg");
  });
});

describe("youtubeVideoIdFromUrl", () => {
  it("parses watch, short, and ytimg URLs", () => {
    expect(youtubeVideoIdFromUrl("dQw4w9WgXcQ")).toBe("dQw4w9WgXcQ");
    expect(youtubeVideoIdFromUrl("https://youtu.be/dQw4w9WgXcQ?t=12")).toBe(
      "dQw4w9WgXcQ"
    );
    expect(
      youtubeVideoIdFromUrl(
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
      )
    ).toBe("dQw4w9WgXcQ");
  });
});

describe("moveItem", () => {
  it("moves an element and leaves other indexes intact", () => {
    expect(moveItem(["a", "b", "c", "d"], 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(moveItem(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(moveItem(["a", "b"], 0, 0)).toEqual(["a", "b"]);
  });
});

describe("safeHref", () => {
  it("passes http and https URLs", () => {
    expect(safeHref("https://example.com/a?b=1")).toBe(
      "https://example.com/a?b=1"
    );
    expect(safeHref(" http://example.com ")).toBe("http://example.com/");
  });

  it("drops every other scheme and bad input", () => {
    expect(safeHref("javascript:alert(1)")).toBeUndefined();
    expect(safeHref("JaVaScRiPt:alert(1)")).toBeUndefined();
    expect(safeHref("data:text/html,<script>")).toBeUndefined();
    expect(safeHref("//evil.example/x")).toBeUndefined();
    expect(safeHref("not a url")).toBeUndefined();
    expect(safeHref("")).toBeUndefined();
    expect(safeHref(null)).toBeUndefined();
  });
});
