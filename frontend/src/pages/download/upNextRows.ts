import type { DownloadJob } from "../../types";

/** As many videos in a row from one channel get its name as a heading. */
const HEADED_RUN = 3;

interface Row {
  job: DownloadJob;
  position: number;
  heading: { channel: string; count: number } | null;
  /** Under a heading that names its channel. */
  grouped: boolean;
}

/** The rows to list, with a channel named once above a run of its videos. */
export function withHeadings(jobs: DownloadJob[], left: Set<number>): Row[] {
  const channelOf = (job: DownloadJob) => job.channel_override ?? job.channel;
  const rows: Row[] = jobs.flatMap((job, index) =>
    left.has(job.id)
      ? []
      : [{ job, position: index + 1, heading: null, grouped: false }]
  );
  for (let start = 0; start < rows.length;) {
    const channel = channelOf(rows[start]!.job);
    let end = start + 1;
    while (end < rows.length && channelOf(rows[end]!.job) === channel) end += 1;
    if (channel && end - start >= HEADED_RUN) {
      rows[start]!.heading = { channel, count: end - start };
      for (let i = start; i < end; i += 1) rows[i]!.grouped = true;
    }
    start = end;
  }
  return rows;
}
