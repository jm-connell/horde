import { describe, expect, it } from "vitest";
import { codecFamily, trackQuality } from "./decodeCapability";

describe("trackQuality", () => {
  it("names a 16:9 picture by its height", () => {
    expect(trackQuality({ width: 3840, height: 2160 })).toBe(2160);
    expect(trackQuality({ width: 1280, height: 720 })).toBe(720);
    expect(trackQuality({ width: 854, height: 480 })).toBe(480);
    expect(trackQuality({ width: 256, height: 144 })).toBe(144);
  });

  it("names a wide picture by its long side, as YouTube does", () => {
    // 1920x960 is listed as 1080p, not 960p.
    expect(trackQuality({ width: 1920, height: 960 })).toBe(1080);
    expect(trackQuality({ width: 3840, height: 1600 })).toBe(2160);
    expect(trackQuality({ width: 2048, height: 1080 })).toBe(1080);
  });

  it("names a portrait picture by its long side too", () => {
    expect(trackQuality({ width: 1080, height: 1920 })).toBe(1080);
    expect(trackQuality({ width: 720, height: 1280 })).toBe(720);
  });

  it("is 0 for a track without a size", () => {
    expect(trackQuality({})).toBe(0);
    expect(trackQuality({ width: null, height: null })).toBe(0);
    expect(trackQuality({ width: 0, height: 0 })).toBe(0);
  });
});

describe("codecFamily", () => {
  it("reads the family from a codec string in any case", () => {
    expect(codecFamily("av01.0.08M.08")).toBe("av01");
    expect(codecFamily("VP09.00.40.08")).toBe("vp09");
    expect(codecFamily("avc1.640028")).toBe("avc1");
  });

  it("takes the short vp9 name for VP9", () => {
    expect(codecFamily("vp9")).toBe("vp09");
  });

  it("is null for another codec or none", () => {
    expect(codecFamily("hev1.1.6.L93.B0")).toBeNull();
    expect(codecFamily("")).toBeNull();
    expect(codecFamily(null)).toBeNull();
    expect(codecFamily(undefined)).toBeNull();
  });
});
