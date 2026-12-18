import { describe, expect, it } from "vitest";
import {
  describeEstimate,
  describeRestoredCounts,
  formatModeLabel,
  queueAllPrompt,
  passphraseReady,
  reportItemLabel,
  restartedSince,
  restoreReasonLabel,
  restoreReasonTitle,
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
  it("labels the other reasons", () => {
    expect(restoreReasonLabel("not_queued")).toBe("Not queued");
    expect(restoreReasonLabel("downloading")).toBe("Downloading");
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

describe("formatModeLabel", () => {
  it("names each mode", () => {
    expect(formatModeLabel("unrecoverable")).toBe(
      "Only videos that can't be downloaded again"
    );
    expect(formatModeLabel("none")).toBe("No videos");
    expect(formatModeLabel("all")).toBe("All videos");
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

describe("restoreReasonTitle", () => {
  it("is the short name of each group", () => {
    expect(restoreReasonTitle("unrecoverable")).toBe(
      "Can't be downloaded again"
    );
    expect(restoreReasonTitle("failed")).toBe("Download failed");
  });
});

describe("passphraseReady", () => {
  it("needs the same passphrase twice", () => {
    expect(passphraseReady("horse", "horse")).toBe(true);
    expect(passphraseReady("horse", "horsE")).toBe(false);
    expect(passphraseReady("", "")).toBe(false);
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
  it("speaks of one video in the singular", () => {
    expect(queueAllPrompt(1, 1.5e9)).toBe(
      "1 video can be downloaded again (about 1.5 GB). Queue it?"
    );
  });
  it("leaves the size out when no size is known", () => {
    expect(queueAllPrompt(4, 0)).toBe(
      "4 videos can be downloaded again. Queue them all?"
    );
  });
});
