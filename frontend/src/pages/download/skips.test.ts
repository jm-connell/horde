import { describe, expect, it } from "vitest";
import { toastBulkSkips } from "./skips";

/** The toasts shown for links skipped for `reasons`, one link per reason. */
function toastsFor(reasons: string[]): string[] {
  const shown: string[] = [];
  toastBulkSkips(
    reasons.map((reason, i) => ({
      url: `https://example.invalid/watch?v=${i}`,
      reason,
    })),
    (message) => shown.push(message)
  );
  return shown;
}

describe("toastBulkSkips", () => {
  it("says nothing when no link was skipped", () => {
    expect(toastsFor([])).toEqual([]);
  });

  it("sums the skipped links up in one toast, counting each reason", () => {
    expect(
      toastsFor(["already_queued", "already_in_library", "already_queued"])
    ).toEqual(["Already queued (2) · Already in library"]);
  });

  it("does not count playlist links: its wording already covers them", () => {
    expect(toastsFor(["playlist", "playlist"])).toEqual([
      "Skipped playlist or channel link — paste it alone to import.",
    ]);
  });

  it("shows a reason it has no wording for as the server sent it", () => {
    expect(toastsFor(["too_long", "duplicate_in_paste"])).toEqual([
      "too_long · Skipped duplicate links",
    ]);
  });
});
