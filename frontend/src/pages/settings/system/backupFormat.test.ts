import { describe, expect, it } from "vitest";
import {
  describeEstimate,
  describeRestoredCounts,
  noVideosHint,
  queueAllPrompt,
  reportItemLabel,
  restartedSince,
  restoreReasonLabel,
  zipFirstMemberName,
} from "./backupFormat";

describe("describeEstimate", () => {
  it("gives the size alone when no video files are included", () => {
    expect(describeEstimate({ bytes: 45_000_000, videos: 0 })).toBe(
      "About 45 MB"
    );
  });
  it("adds the number of videos", () => {
    expect(describeEstimate({ bytes: 3.2e12, videos: 4210 })).toBe(
      "About 3.2 TB (4,210 videos)"
    );
  });
  it("says one video, not one videos", () => {
    expect(describeEstimate({ bytes: 1.5e9, videos: 1 })).toBe(
      "About 1.5 GB (1 video)"
    );
  });
});

describe("noVideosHint", () => {
  const library = (unrecoverable: number, all: number) =>
    noVideosHint({
      none: { bytes: 1, videos: 0 },
      unrecoverable: { bytes: 1, videos: unrecoverable },
      all: { bytes: 1, videos: all },
    });
  it("says how many videos of this library would not come back", () => {
    expect(library(5, 7)).toBe(
      "Leaves out 5 videos that can't be downloaded again. A restore downloads the rest."
    );
    expect(library(1, 1)).toBe(
      "Leaves out 1 video that can't be downloaded again."
    );
  });
  it("promises everything back only when every video has a link", () => {
    expect(library(0, 7)).toBe("A restore downloads them again.");
    expect(noVideosHint(undefined)).toBe(
      "A restore downloads them again, except imported files with no link."
    );
  });
});

describe("restoreReasonLabel", () => {
  it("explains a video that can't be downloaded again", () => {
    expect(restoreReasonLabel("unrecoverable")).toBe(
      "Can't be downloaded again: imported file, not in the backup"
    );
  });
  it("adds the error to a failed download", () => {
    expect(restoreReasonLabel("failed", "Video unavailable")).toBe(
      "Download failed: Video unavailable"
    );
  });
  it("says only that the download failed when there is no error", () => {
    expect(restoreReasonLabel("failed")).toBe("Download failed");
  });
});

describe("reportItemLabel", () => {
  it("names a known kind of failure", () => {
    expect(
      reportItemLabel({
        reason: "failed",
        error: "ERROR: [youtube] abc: Video unavailable",
        error_kind: "unavailable",
      })
    ).toBe("Download failed: Unavailable");
  });
  it("falls back to the error message", () => {
    expect(
      reportItemLabel({
        reason: "failed",
        error: "Something odd",
        error_kind: "unknown",
      })
    ).toBe("Download failed: Something odd");
  });
});

/** A zip local file header for `name` (the fields the sniff reads). */
function localHeader(name: string, extra = 0): Uint8Array {
  const nameBytes = new TextEncoder().encode(name);
  const bytes = new Uint8Array(30 + nameBytes.length + extra);
  const view = new DataView(bytes.buffer);
  view.setUint32(0, 0x04034b50, true);
  view.setUint16(26, nameBytes.length, true);
  view.setUint16(28, extra, true);
  bytes.set(nameBytes, 30);
  return bytes;
}

describe("zipFirstMemberName", () => {
  it("reads the first member's name", () => {
    expect(zipFirstMemberName(localHeader("data.enc"))).toBe("data.enc");
    expect(zipFirstMemberName(localHeader("horde.db", 4))).toBe("horde.db");
  });
  it("gives null for something that is not a zip", () => {
    expect(zipFirstMemberName(new TextEncoder().encode("hello world"))).toBe(
      null
    );
    expect(zipFirstMemberName(new Uint8Array(0))).toBe(null);
  });
  it("gives null when the name is cut off", () => {
    expect(zipFirstMemberName(localHeader("data.enc").slice(0, 33))).toBe(null);
  });
});

describe("restartedSince", () => {
  it("is true once another process answers", () => {
    expect(restartedSince("a", "b", false)).toBe(true);
  });
  it("is false while the same process still answers", () => {
    expect(restartedSince("a", "a", false)).toBe(false);
    expect(restartedSince("a", "a", true)).toBe(false);
  });
  it("without the first boot, needs the server to have been down", () => {
    expect(restartedSince(null, "b", false)).toBe(false);
    expect(restartedSince(null, "b", true)).toBe(true);
  });
});

describe("describeRestoredCounts", () => {
  it("lists videos, accounts and playlists", () => {
    expect(
      describeRestoredCounts({
        videos: 1204,
        users: 3,
        playlists: 12,
        unrecoverable: 0,
      })
    ).toBe("1,204 videos, 3 accounts and 12 playlists");
  });
  it("uses the singular for one of each", () => {
    expect(
      describeRestoredCounts({
        videos: 1,
        users: 1,
        playlists: 1,
        unrecoverable: 0,
      })
    ).toBe("1 video, 1 account and 1 playlist");
  });
});

describe("queueAllPrompt", () => {
  it("gives the number of videos and their size", () => {
    expect(queueAllPrompt(1200, 3.2e11)).toBe(
      "1,200 videos can be downloaded again (about 320 GB). Queue them all?"
    );
  });
  it("leaves the size out when no size is known", () => {
    expect(queueAllPrompt(4, 0)).toBe(
      "4 videos can be downloaded again. Queue them all?"
    );
  });
});
