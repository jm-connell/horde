import { describe, expect, it } from "vitest";
import { allowsVideo, limitsOf } from "./limits";
// The server's rule is tested with the same cases (backend/tests/test_parental.py).
import cases from "./limits.cases.json";

describe("allowsVideo", () => {
  it.each(cases)("$why", ({ allowed, channel_url, channel, expected }) => {
    expect(allowsVideo(allowed, { channel_url, channel })).toBe(expected);
  });

  it("allows everything without limits", () => {
    expect(allowsVideo(null, { channel_url: null, channel: null })).toBe(true);
  });
});

describe("limitsOf", () => {
  const member = { isAdmin: false, permissions: ["offline_download" as const] };
  const kiln = [{ url: null, name: "Kiln" }];

  it("goes by what the server said", () => {
    expect(limitsOf({ ...member, allowedChannels: kiln })).toEqual(kiln);
    expect(limitsOf({ ...member, allowedChannels: null })).toBeNull();
  });

  it("never limits an administrator", () => {
    expect(
      limitsOf({ isAdmin: true, permissions: [], allowedChannels: kiln })
    ).toBeNull();
  });

  it("allows nothing when an older version did not note the limits", () => {
    expect(limitsOf(member)).toEqual([]);
    expect(limitsOf({ isAdmin: false, permissions: [] })).toEqual([]);
  });

  it("knows an account with more permissions than a limited one has none", () => {
    expect(
      limitsOf({
        isAdmin: false,
        permissions: ["offline_download", "download"],
      })
    ).toBeNull();
  });
});
