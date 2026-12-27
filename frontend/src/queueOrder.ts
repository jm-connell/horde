import type { DownloadJob } from "./types";

/** Where a job stands in the download queue; lowest goes first. */
export function queueRank(job: DownloadJob): number {
  return job.queue_rank ?? job.id;
}

/**
 * The jobs after `jobId` was put right behind `afterId` (null: first). Mirrors
 * move_in_queue on the server: the waiting jobs trade the ranks they have.
 */
export function moveInQueue(
  jobs: DownloadJob[],
  jobId: number,
  afterId: number | null
): DownloadJob[] {
  const waiting = jobs
    .filter((job) => job.status === "queued" || job.id === jobId)
    .sort((a, b) => queueRank(a) - queueRank(b));
  const order = waiting.map((job) => job.id).filter((id) => id !== jobId);
  order.splice(afterId === null ? 0 : order.indexOf(afterId) + 1, 0, jobId);
  const ranks = new Map(order.map((id, i) => [id, queueRank(waiting[i]!)]));
  return jobs.map((job) => {
    const rank = ranks.get(job.id);
    return rank === undefined || rank === queueRank(job)
      ? job
      : { ...job, queue_rank: rank };
  });
}
