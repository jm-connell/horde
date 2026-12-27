import { memo, useId, useState } from "react";
import DownloadJobCard from "../../components/DownloadJobCard";
import { ChevronIcon, CloseIcon } from "../../components/icons";
import { useConfirm } from "../../context/ConfirmContext";
import { useDownloads } from "../../context/DownloadContext";
import type { ChannelStat, DownloadJob, ProgressEvent } from "../../types";
import { youtubeListThumbnailUrl } from "../../utils";

/** With more waiting downloads than this, they fold into the Up next list. */
export const UP_NEXT_FOLD = 10;

/** The waiting downloads of a long queue: one folded line, a scrolling list when open. */
export default function UpNext({
  jobs,
  progress,
  channels,
}: {
  jobs: DownloadJob[];
  progress: Record<number, ProgressEvent>;
  channels: ChannelStat[];
}) {
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const listId = useId();

  return (
    <div className="ui-panel rounded-xl bg-ink-900 ring-1 ring-ink-700">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => setOpen((v) => !v)}
        className="ui-interactive flex min-h-11 w-full items-center gap-2 rounded-xl px-4 py-2 text-left text-sm"
      >
        <ChevronIcon
          className={`text-gray-400 transition-transform duration-200 ease-fluid ${
            open ? "" : "-rotate-90"
          }`}
        />
        <span className="font-medium text-gray-200">Up next</span>
        <span className="text-muted">
          {jobs.length.toLocaleString("en-US")} waiting
        </span>
      </button>
      {open && (
        // Rendered only while open: a whole channel can be thousands of rows.
        <ul
          id={listId}
          aria-label="Up next"
          className="max-h-96 overflow-y-auto border-t border-ink-700 p-2"
        >
          {jobs.map((job, index) =>
            editingId === job.id ? (
              <li key={job.id} className="py-2">
                <DownloadJobCard
                  job={job}
                  live={progress[job.id]}
                  channels={channels}
                  active
                />
              </li>
            ) : (
              <UpNextRow
                key={job.id}
                job={job}
                live={progress[job.id]}
                position={index + 1}
                onEdit={setEditingId}
              />
            )
          )}
        </ul>
      )}
    </div>
  );
}

// Memoized: a progress tick of the running download must not redraw every row.
const UpNextRow = memo(function UpNextRow({
  job,
  live,
  position,
  onEdit,
}: {
  job: DownloadJob;
  live?: ProgressEvent;
  position: number;
  onEdit: (id: number) => void;
}) {
  const { cancelJob } = useDownloads();
  const confirm = useConfirm();
  const title = job.title_override ?? live?.title ?? job.title;
  const channel = job.channel_override ?? live?.channel ?? job.channel;
  const thumbnail = youtubeListThumbnailUrl(job.url, job.thumbnail_url);
  const name = title || job.url;

  const cancel = async () => {
    const ok = await confirm({
      title: "Cancel this download?",
      body: name,
      confirmLabel: "Cancel download",
      danger: true,
    });
    if (ok) await cancelJob(job.id);
  };

  return (
    // Rows out of view are not laid out, so thousands stay quick to scroll.
    <li className="flex items-center gap-1 [contain-intrinsic-size:auto_3.25rem] [content-visibility:auto]">
      <button
        type="button"
        onClick={() => onEdit(job.id)}
        aria-label={`Edit ${name}`}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg p-1.5 text-left hover:bg-ink-800"
      >
        <span className="w-9 shrink-0 text-right text-xs text-muted tabular-nums">
          {position}
        </span>
        <span className="h-10 w-18 shrink-0 overflow-hidden rounded-sm bg-ink-800">
          {thumbnail && (
            <img
              src={thumbnail}
              alt=""
              width={72}
              height={40}
              loading="lazy"
              decoding="async"
              className="h-full w-full object-cover"
            />
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm text-gray-200">{name}</span>
          {channel && (
            <span className="block truncate text-xs text-muted">{channel}</span>
          )}
        </span>
      </button>
      <button
        type="button"
        onClick={() => void cancel()}
        aria-label={`Cancel ${name}`}
        title="Cancel download"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-gray-400 hover:bg-danger/10 hover:text-danger"
      >
        <CloseIcon />
      </button>
    </li>
  );
});
