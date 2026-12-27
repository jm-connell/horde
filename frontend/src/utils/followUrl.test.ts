import { describe, expect, it } from "vitest";
import {
  channelIdentityKeys,
  formatViewers,
  isYoutubeChannelUrl,
  normalizeChannelUrl,
  sameChannelUrl,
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

describe("channelIdentityKeys", () => {
  it("adds handle, id and legacy-slug keys", () => {
    expect(channelIdentityKeys("https://youtube.com/@Foo")).toEqual(
      new Set(["url:https://youtube.com/@foo", "handle:@foo"])
    );
    expect(channelIdentityKeys("https://youtube.com/channel/UCabc")).toEqual(
      new Set(["url:https://youtube.com/channel/UCabc", "id:UCabc"])
    );
    expect(channelIdentityKeys("youtube.com/c/SomeName")).toEqual(
      new Set(["url:https://youtube.com/c/SomeName", "c:somename"])
    );
    expect(channelIdentityKeys("https://youtube.com/user/SomeName")).toEqual(
      new Set(["url:https://youtube.com/user/SomeName", "user:somename"])
    );
  });

  it("is empty for unparseable URLs", () => {
    expect(channelIdentityKeys("not a url")).toEqual(new Set());
    expect(channelIdentityKeys("  ")).toEqual(new Set());
  });
});

describe("sameChannelUrl", () => {
  const handleUrl = "https://youtube.com/@MyChannel";
  const idUrl = "https://youtube.com/channel/UCabc123";

  it("matches the same URL twice", () => {
    expect(
      sameChannelUrl(handleUrl, "My Channel", handleUrl, "My Channel")
    ).toBe(true);
    expect(sameChannelUrl(idUrl, "My Channel", idUrl, "My Channel")).toBe(true);
  });

  it("matches a handle URL with a channel-id URL when names agree", () => {
    expect(sameChannelUrl(handleUrl, "My Channel", idUrl, "my channel")).toBe(
      true
    );
    expect(
      sameChannelUrl(idUrl, "  My Channel ", handleUrl, "MY CHANNEL")
    ).toBe(true);
  });

  it("rejects a handle URL and channel-id URL with different names", () => {
    expect(
      sameChannelUrl(handleUrl, "My Channel", idUrl, "Other Channel")
    ).toBe(false);
  });

  it("rejects a handle URL and channel-id URL with a blank or undefined name", () => {
    expect(sameChannelUrl(handleUrl, "", idUrl, "My Channel")).toBe(false);
    expect(sameChannelUrl(handleUrl, "My Channel", idUrl, undefined)).toBe(
      false
    );
    expect(sameChannelUrl(handleUrl, null, idUrl, null)).toBe(false);
  });

  it("rejects two different handles with the same name", () => {
    expect(
      sameChannelUrl(
        "https://youtube.com/@One",
        "Same Name",
        "https://youtube.com/@Two",
        "Same Name"
      )
    ).toBe(false);
  });

  it("rejects two different channel ids with the same name", () => {
    expect(
      sameChannelUrl(
        "https://youtube.com/channel/UCone",
        "Same Name",
        "https://youtube.com/channel/UCtwo",
        "Same Name"
      )
    ).toBe(false);
  });

  it("rejects blank, null or unparseable URLs", () => {
    expect(sameChannelUrl("", "My Channel", idUrl, "My Channel")).toBe(false);
    expect(sameChannelUrl(null, "My Channel", idUrl, "My Channel")).toBe(false);
    expect(
      sameChannelUrl(handleUrl, "My Channel", undefined, "My Channel")
    ).toBe(false);
    expect(sameChannelUrl("not a url", "My Channel", idUrl, "My Channel")).toBe(
      false
    );
  });

  it("matches two URLs that share a handle even when the names differ", () => {
    expect(
      sameChannelUrl(
        "https://youtube.com/@Foo",
        "Name A",
        "https://www.youtube.com/@foo/videos",
        "Name B"
      )
    ).toBe(true);
  });

  it("rejects a legacy /c/ slug against a @handle with the same name", () => {
    expect(
      sameChannelUrl(
        "https://youtube.com/c/SomeName",
        "Some Name",
        "https://youtube.com/@SomeName",
        "Some Name"
      )
    ).toBe(false);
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
  ];
  it.each(cases)("%s", (raw, expected) => {
    expect(normalizeChannelUrl(raw)).toBe(expected);
  });
});
