import { describe, expect, it } from "vitest";
import { streamUrlFromHref, watchKey } from "./watchHref";

describe("streamUrlFromHref", () => {
  it("reads the stream link only", () => {
    expect(
      streamUrlFromHref("/watch?url=https%3A%2F%2Fy.test%2Fw%3Fv%3D1&channel=C")
    ).toBe("https://y.test/w?v=1");
    expect(streamUrlFromHref("/watch/12")).toBeNull();
    expect(streamUrlFromHref("/watch?channel=C")).toBeNull();
    expect(streamUrlFromHref(null)).toBeNull();
  });
});

describe("watchKey", () => {
  it("names a library video by id and a stream by its link", () => {
    expect(watchKey("/watch/12")).toBe("12");
    expect(watchKey("/watch/12?t=30")).toBe("12");
    expect(watchKey("/watch/-3")).toBe("-3");
    expect(
      watchKey("/watch?url=https%3A%2F%2Fy.test%2Fw%3Fv%3D1&channel=C")
    ).toBe("https://y.test/w?v=1");
    expect(watchKey("/watch/12x")).toBeNull();
    expect(watchKey("/history")).toBeNull();
  });
});
