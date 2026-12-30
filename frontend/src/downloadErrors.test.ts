import { describe, expect, it } from "vitest";
import { ApiError } from "./api/client";
import {
  canRetryLookup,
  downloadErrorHint,
  downloadErrorLabel,
  downloadErrorToast,
  extractFailureCopy,
  retryCountdown,
} from "./downloadErrors";

describe("downloadErrors", () => {
  it("labels and hints known kinds", () => {
    expect(downloadErrorLabel("bot")).toBe("Bot check");
    expect(downloadErrorLabel("cookies")).toBe("Age-restricted / private");
    // The server's message knows whether the provider answers; a hint does not.
    expect(downloadErrorHint("bot")).toBeNull();
    expect(downloadErrorHint("pot")).toBeNull();
    expect(downloadErrorHint("cookies")).toMatch(/retries|signed-in|access/i);
    expect(downloadErrorLabel(null)).toBe("Failed");
    expect(downloadErrorHint("unknown")).toBeNull();
    expect(downloadErrorLabel("network")).toBe("Can’t reach site");
    expect(downloadErrorHint("network")).toMatch(/internet/);
    expect(downloadErrorLabel("disk_full")).toBe("Disk full");
  });

  it("offers to look again unless it is about the video itself", () => {
    const failed = (kind?: string, status = 400) =>
      new ApiError("no", { status, extra: kind ? { error_kind: kind } : {} });
    for (const kind of ["bot", "pot", "rate_limit", "network", "unknown"]) {
      expect(canRetryLookup(failed(kind))).toBe(true);
    }
    for (const kind of ["members", "cookies", "unavailable"]) {
      expect(canRetryLookup(failed(kind))).toBe(false);
    }
    expect(canRetryLookup(failed())).toBe(false);
    expect(canRetryLookup(failed(undefined, 504))).toBe(true);
    expect(canRetryLookup(new TypeError("Failed to fetch"))).toBe(true);
  });

  it("splits extract failure target from the message", () => {
    expect(
      extractFailureCopy({
        message: 'Gated. On: "Secret" · Channel',
        target: '"Secret" · Channel',
      })
    ).toEqual({
      target: '"Secret" · Channel',
      message: "Gated.",
      details: null,
    });
  });

  it("names the video under a target that does not", () => {
    const failure = {
      message: "Rate limited.",
      target: "youtube.com/watch?v=OG_qqunpIWM",
      title: "Some clip",
      channel: "Some channel",
    };
    expect(extractFailureCopy(failure).details).toBe(
      "Some clip · Some channel"
    );
    expect(
      extractFailureCopy({ ...failure, target: "Some channel · video abc" })
        .details
    ).toBe("Some clip");
    expect(
      extractFailureCopy({ ...failure, title: null, channel: "" }).details
    ).toBeNull();
  });

  it("counts down to the retry", () => {
    const now = Date.parse("2026-11-30T02:00:00Z");
    expect(retryCountdown("2026-11-30T02:41:52Z", now)).toBe(
      "Retrying in 41:52"
    );
    expect(retryCountdown("2026-11-30T03:05:09.400+00:00", now)).toBe(
      "Retrying in 1:05:10"
    );
    expect(retryCountdown("2026-11-30T02:00:00Z", now)).toBe("Retrying now");
    expect(retryCountdown("2026-11-30T01:59:00Z", now)).toBe("Retrying now");
    expect(retryCountdown("not a date", now)).toBeNull();
  });

  it("composes toast messages", () => {
    expect(downloadErrorToast("bot", "blocked")).toBe("Bot check: blocked");
    expect(downloadErrorToast("unknown", "raw msg")).toBe("raw msg");
    expect(downloadErrorToast(null, null)).toBe("Download failed");
    expect(downloadErrorToast("cancelled", "Cancelled")).toBe("Cancelled");
    expect(downloadErrorToast("cancelled", "Download failed: boom")).toBe(
      "Cancelled"
    );
  });
});
