import { describe, expect, it } from "vitest";
import type { DownloadJob } from "../../types";
import { withHeadings } from "./upNextRows";

const jobs = (...channels: (string | null)[]) =>
  channels.map((channel, i) => ({ id: i + 1, channel }) as DownloadJob);
const shown = (list: DownloadJob[], left: number[] = []) =>
  withHeadings(list, new Set(left)).map((row) =>
    row.heading
      ? `${row.heading.channel} ${row.heading.count}: ${row.position}`
      : `${row.grouped ? "" : "alone "}${row.position}`
  );

describe("withHeadings", () => {
  it("names a channel once above a run of its videos", () => {
    expect(shown(jobs("A", "A", "A", "B", "C", "C"))).toEqual([
      "A 3: 1",
      "2",
      "3",
      "alone 4",
      "alone 5",
      "alone 6",
    ]);
  });

  it("starts again after another channel's video was moved in between", () => {
    expect(shown(jobs("A", "A", "A", "B", "A", "A", "A"))).toEqual([
      "A 3: 1",
      "2",
      "3",
      "alone 4",
      "A 3: 5",
      "6",
      "7",
    ]);
  });

  it("leaves out opened downloads, which keep their place in the queue", () => {
    expect(shown(jobs("A", "A", "A", "A"), [2])).toEqual(["A 3: 1", "3", "4"]);
  });

  it("does not head videos whose channel is not known", () => {
    expect(shown(jobs(null, null, null))).toEqual([
      "alone 1",
      "alone 2",
      "alone 3",
    ]);
  });
});
