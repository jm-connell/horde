import { describe, expect, it } from "vitest";
import {
  followOf,
  formatViewers,
  isYoutubeChannelUrl,
  normalizeChannelUrl,
} from "./followUrl";

describe("normalizeChannelUrl", () => {
  it("returns null for blanks", () => {
    expect(normalizeChannelUrl("  ")).toBeNull();
  });
});

describe("isYoutubeChannelUrl", () => {
  it("accepts youtube hosts only", () => {
    expect(isYoutubeChannelUrl("https://www.youtube.com/@a")).toBe(true);
    expect(isYoutubeChannelUrl("https://vimeo.com/a")).toBe(false);
    expect(isYoutubeChannelUrl(null)).toBe(false);
  });
});

describe("formatViewers", () => {
  it("formats counts", () => {
    expect(formatViewers(null)).toBeNull();
    expect(formatViewers(950)).toBe("950 watching");
    expect(formatViewers(1234)).toBe("1.2K watching");
    expect(formatViewers(2_500_000)).toBe("2.5M watching");
  });
});

describe("followOf", () => {
  const follow = (path: string, name: string | null = "Same") => ({
    channel_url: `https://youtube.com/${path}`,
    channel_name: name,
  });
  it.each([
    ["its own URL, whatever the name", [follow("@a", "Other")], "@a", "@a"],
    ["the handle, from the id page", [follow("@a")], "channel/UC1", "@a"],
    [
      "the id, from the handle page",
      [follow("channel/UC1")],
      "@a",
      "channel/UC1",
    ],
    ["nothing for another name", [follow("@a", "Other")], "channel/UC1", null],
    ["nothing for another handle", [follow("@a")], "@b", null],
    [
      "nothing when two follows have the name",
      [follow("@a"), follow("channel/UC1")],
      "channel/UC2",
      null,
    ],
  ])("finds %s", (_what, follows, page, expected) => {
    const found = followOf(follows, `https://youtube.com/${page}`, "Same");
    expect(found?.channel_url ?? null).toBe(
      expected && `https://youtube.com/${expected}`
    );
  });
});

// Same table as NORMALIZE_CASES in backend/tests/test_live_hls.py.
describe("normalizeChannelUrl matches the server", () => {
  const cases: [string, string][] = [
    ["https://www.youtube.com/@Foo/live", "https://youtube.com/@foo"],
    ["http://youtube.com:443/@Foo/Videos/", "https://youtube.com/@foo"],
    ["m.youtube.com/channel/UCabc?x=1", "https://youtube.com/channel/UCabc"],
    [
      "https://www.youtube.com/channel/UCAbC/streams",
      "https://youtube.com/channel/UCAbC",
    ],
    ["youtube.com/c/SomeName", "https://youtube.com/c/SomeName"],
    ["https://youtube.com/@x/featured/live", "https://youtube.com/@x"],
    [
      "https://www.youtube.com/@Ünal/videos?view=0",
      "https://youtube.com/@ünal",
    ],
    ["https://www.youtube.com/@%C3%9Cnal", "https://youtube.com/@%c3%9cnal"],
  ];
  it.each(cases)("%s", (raw, expected) => {
    expect(normalizeChannelUrl(raw)).toBe(expected);
  });
});
