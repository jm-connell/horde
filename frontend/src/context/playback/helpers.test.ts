import { expect, it } from "vitest";
import type { Video } from "../../types";
import { isAudioOnly } from "./helpers";

it("tells a file with sound only from one with a picture", () => {
  const file = (extra: Partial<Video>) =>
    isAudioOnly({ file_path: "A/2024/T.mp4", ...extra } as Video);

  expect(file({ acodec: "aac", vcodec: null })).toBe(true);
  expect(file({ acodec: "aac", vcodec: "h264" })).toBe(false);
  // A silent video, and one whose codecs are not on record yet.
  expect(file({ acodec: null, vcodec: "vp9" })).toBe(false);
  expect(file({ acodec: null, vcodec: null })).toBe(false);
  // Saved to this device: no codecs, but an audio file keeps its extension.
  expect(file({ file_path: "_device/7/Song.m4a" })).toBe(true);
  expect(file({ file_path: "_device/7/Clip.webm" })).toBe(false);
});
