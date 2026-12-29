import { describe, expect, it } from "vitest";
import { metadataSyncSummary } from "./metadataSync";
import type { MetadataSyncStatus } from "./types";

function status(over: Partial<MetadataSyncStatus>): MetadataSyncStatus {
  return {
    running: false,
    total: 0,
    done: 0,
    failed: 0,
    skipped: 0,
    fields: [],
    ...over,
  };
}

describe("metadataSyncSummary", () => {
  it("counts what was synced", () => {
    expect(metadataSyncSummary(status({ done: 1 }))).toBe("Synced 1 video");
    expect(metadataSyncSummary(status({ done: 3 }))).toBe("Synced 3 videos");
  });

  it("says why videos were not synced", () => {
    expect(
      metadataSyncSummary(status({ failed: 2, last_error_kind: "bot" }))
    ).toBe(
      "Could not sync 2 videos, last error: YouTube is refusing this server for now"
    );
    expect(
      metadataSyncSummary(
        status({ done: 2, failed: 1, skipped: 1, last_error_kind: "network" })
      )
    ).toBe(
      "Synced 2 videos. Could not sync 1 video: the site did not answer. " +
        "Skipped 1 video without a source link"
    );
  });

  it("shows an error it has no words for as it is", () => {
    expect(
      metadataSyncSummary(
        status({
          failed: 1,
          last_error_kind: "unknown",
          last_error: "ERROR: Unsupported URL",
        })
      )
    ).toBe("Could not sync 1 video: Unsupported URL");
    expect(metadataSyncSummary(status({ failed: 1 }))).toBe(
      "Could not sync 1 video: the server log has the details"
    );
  });

  it("does not call an interrupted sync done", () => {
    expect(metadataSyncSummary(status({}))).toBe(
      "The metadata sync did not finish"
    );
  });
});
