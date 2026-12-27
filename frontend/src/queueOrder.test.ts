import { describe, expect, it } from "vitest";
import { moveInQueue, queueRank } from "./queueOrder";
import type { DownloadJob } from "./types";

const job = (id: number, status = "queued", queue_rank: number | null = null) =>
  ({ id, status, queue_rank }) as DownloadJob;
const order = (jobs: DownloadJob[]) =>
  [...jobs].sort((a, b) => queueRank(a) - queueRank(b)).map((j) => j.id);

describe("moveInQueue", () => {
  const queue = [job(1, "downloading"), job(2), job(3), job(4), job(5)];

  it.each([
    [5, null, [1, 5, 2, 3, 4]],
    [2, 4, [1, 3, 4, 2, 5]],
    [5, 2, [1, 2, 5, 3, 4]],
    [2, null, [1, 2, 3, 4, 5]],
  ])("puts %s after %s", (id, after, expected) => {
    expect(order(moveInQueue(queue, id, after))).toEqual(expected);
  });

  it("keeps later downloads at the end, and jobs it did not move as they were", () => {
    const moved = moveInQueue(moveInQueue(queue, 5, null), 4, 5);
    expect(order([...moved, job(6)])).toEqual([1, 5, 4, 2, 3, 6]);
    expect(moved[0]).toBe(queue[0]);
  });

  it("moves a job whose row still says it is downloading", () => {
    expect(order(moveInQueue(queue, 1, 3))).toEqual([2, 3, 1, 4, 5]);
  });
});
