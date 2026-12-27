import {
  memo,
  useCallback,
  useId,
  useRef,
  useState,
  type DragEvent,
} from "react";
import {
  ChevronIcon,
  CloseIcon,
  GripIcon,
  ToTopIcon,
} from "../../components/icons";
import { button } from "../../components/buttons";
import { beginReorderDrag } from "../../components/playlistChrome";
import { useAuth } from "../../context/AuthContext";
import { useConfirm } from "../../context/ConfirmContext";
import { useDownloads } from "../../context/DownloadContext";
import type { DownloadJob, ProgressEvent } from "../../types";
import { PRESET_LABELS, resolveQualityPreset } from "../../presets";
import { youtubeListThumbnailUrl } from "../../utils";

/** With more waiting downloads than this, they fold into the Up next list. */
export const UP_NEXT_FOLD = 10;
export const UP_NEXT_TOGGLE_ID = "up-next-toggle";
/** Listed even without a title: these are looked up at once (AHEAD in job_metadata.py). */
const UP_NEXT_FRONT = 20;

function videos(count: number): string {
  return `${count.toLocaleString("en-US")} more video${count === 1 ? "" : "s"}`;
}

/** The waiting downloads of a long queue: one folded line, a scrolling list when open. */
export default function UpNext({
  jobs,
  progress,
  opened,
  onOpen,
}: {
  jobs: DownloadJob[];
  progress: Record<number, ProgressEvent>;
  /** Shown as full cards elsewhere on the page, so left out of the list. */
  opened: Set<number>;
  onOpen: (id: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const { cancelJob, cancelWaiting, moveJob } = useDownloads();
  const { isAdmin } = useAuth();
  const confirm = useConfirm();
  const listId = useId();

  const jobsRef = useRef(jobs);
  jobsRef.current = jobs;
  const dragged = useRef<number | null>(null);
  const [dragOver, setDragOver] = useState<number | null>(null);

  const startDrag = useCallback((event: DragEvent, id: number) => {
    beginReorderDrag(event, String(id), event.currentTarget.closest("li"));
    dragged.current = id;
  }, []);
  const dragOverRow = useCallback((event: DragEvent, id: number) => {
    if (dragged.current === null) return;
    event.preventDefault();
    setDragOver(id);
  }, []);
  const endDrag = useCallback(() => {
    dragged.current = null;
    setDragOver(null);
  }, []);
  // The dragged row takes the place of the one it is dropped on.
  const dropOn = useCallback(
    (event: DragEvent, id: number) => {
      const from = dragged.current;
      if (from === null) return;
      event.preventDefault();
      endDrag();
      const ids = jobsRef.current.map((job) => job.id);
      const to = ids.indexOf(id);
      if (from === id || !ids.includes(from)) return;
      void moveJob(from, ids.indexOf(from) < to ? id : (ids[to - 1] ?? null));
    },
    [endDrag, moveJob]
  );

  // A list of videos comes with their titles, so nearly every row has one. The
  // details take a lookup each, which the server spreads out.
  const isListed = (job: DownloadJob, index: number) =>
    showAll ||
    index < UP_NEXT_FRONT ||
    job.looked_up ||
    !!(job.title_override ?? job.title);
  const rows = jobs.filter((job) => !opened.has(job.id));
  const nameless = jobs.filter(
    (job, index) => !opened.has(job.id) && !isListed(job, index)
  ).length;
  const undetailed = rows.filter((job) => !job.looked_up).length;

  const cancelAll = async () => {
    const count = jobs.length.toLocaleString("en-US");
    const ok = await confirm({
      title: isAdmin
        ? `Cancel ${count} waiting downloads?`
        : "Cancel your waiting downloads?",
      body: isAdmin
        ? "This empties the queue, other people’s downloads too. What is downloading now carries on. Subscribed playlists queue theirs again at the next check, but new uploads waiting to be downloaded automatically do not come back by themselves."
        : "The ones you queued, and those of your playlists. Other people’s stay. Your subscribed playlists queue theirs again at the next check.",
      confirmLabel: "Cancel all",
      cancelLabel: "Keep them",
      danger: true,
    });
    if (ok) await cancelWaiting();
  };

  return (
    <div className="ui-panel rounded-xl bg-ink-900 ring-1 ring-ink-700">
      <div className="flex items-center gap-2 pr-3">
        <button
          id={UP_NEXT_TOGGLE_ID}
          type="button"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          onClick={() => setOpen((v) => !v)}
          className="ui-interactive flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-xl px-4 py-2 text-left text-sm"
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
        <button
          type="button"
          onClick={() => void cancelAll()}
          className={`${button("secondary", "xs")} shrink-0`}
        >
          Cancel all
        </button>
      </div>
      {open && (
        // Rendered only while open: a whole channel can be thousands of rows.
        <ul
          id={listId}
          aria-label="Up next"
          className="max-h-96 overflow-y-auto border-t border-ink-700 p-2"
        >
          {jobs.map((job, index) =>
            opened.has(job.id) || !isListed(job, index) ? null : (
              <UpNextRow
                key={job.id}
                job={job}
                live={progress[job.id]}
                position={index + 1}
                dropTarget={dragOver === job.id}
                onOpen={onOpen}
                onCancel={cancelJob}
                onMove={moveJob}
                onDragStart={startDrag}
                onDragOver={dragOverRow}
                onDrop={dropOn}
                onDragEnd={endDrag}
              />
            )
          )}
        </ul>
      )}
      {open && undetailed > 0 && (
        <div className="flex items-center gap-3 border-t border-ink-700 px-4 py-2.5 text-xs text-muted">
          <span aria-hidden className="flex gap-1">
            {[0, 200, 400].map((delay) => (
              <span
                key={delay}
                style={{ animationDelay: `${delay}ms` }}
                className="h-1.5 w-1.5 rounded-full bg-gray-400 motion-safe:animate-pulse"
              />
            ))}
          </span>
          <span className="min-w-0 flex-1">
            {nameless > 0
              ? `${videos(nameless)} loading…`
              : `Loading details for ${videos(undetailed)}…`}
          </span>
          {nameless > 0 && (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="shrink-0 text-accent hover:underline"
            >
              Show all
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// Memoized, and given its callbacks: with useDownloads() in here, every progress
// tick of the running download would redraw every row.
const UpNextRow = memo(function UpNextRow({
  job,
  live,
  position,
  dropTarget,
  onOpen,
  onCancel,
  onMove,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  job: DownloadJob;
  live?: ProgressEvent;
  position: number;
  dropTarget: boolean;
  onOpen: (id: number) => void;
  onCancel: (id: number) => Promise<void>;
  onMove: (id: number, afterId: number | null) => Promise<void>;
  onDragStart: (event: DragEvent, id: number) => void;
  onDragOver: (event: DragEvent, id: number) => void;
  onDrop: (event: DragEvent, id: number) => void;
  onDragEnd: () => void;
}) {
  const confirm = useConfirm();
  const title = job.title_override ?? live?.title ?? job.title;
  const channel = job.channel_override ?? live?.channel ?? job.channel;
  const thumbnail = youtubeListThumbnailUrl(job.url, job.thumbnail_url);
  const name = title || job.url;
  const quality = resolveQualityPreset(
    job.quality_preset || "best",
    job.available_presets ?? []
  );

  const cancel = async () => {
    const ok = await confirm({
      title: "Cancel this download?",
      body: name,
      confirmLabel: "Cancel download",
      danger: true,
    });
    if (ok) await onCancel(job.id);
  };

  return (
    // Rows out of view are not laid out, so thousands stay quick to scroll.
    <li
      onDragOver={(event) => onDragOver(event, job.id)}
      onDrop={(event) => onDrop(event, job.id)}
      className={`flex items-center rounded-lg transition-[opacity,translate] duration-300 ease-fluid starting:translate-y-1 starting:opacity-0 motion-reduce:starting:translate-y-0 [contain-intrinsic-size:auto_3.25rem] [content-visibility:auto] ${
        dropTarget ? "bg-accent/15" : ""
      }`}
    >
      {/* Touch screens have no drag and drop: "Download next" is the way there. */}
      <span
        draggable
        title="Drag to reorder downloads"
        onDragStart={(event) => onDragStart(event, job.id)}
        onDragEnd={onDragEnd}
        className="flex shrink-0 cursor-grab items-center self-stretch px-1 text-muted hover:text-gray-300 active:cursor-grabbing pointer-coarse:hidden"
      >
        <GripIcon />
      </span>
      <button
        type="button"
        onClick={(event) => {
          // The row leaves for the top: the focus goes to the one after it.
          const row = event.currentTarget.closest("li");
          (row?.nextElementSibling ?? row?.previousElementSibling)
            ?.querySelector<HTMLElement>("[data-next]")
            ?.focus({ preventScroll: true });
          void onMove(job.id, null);
        }}
        data-next
        aria-label={`Download ${name} next`}
        title="Download next"
        className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-gray-400 hover:bg-ink-800 hover:text-accent ${
          position === 1 ? "invisible" : ""
        }`}
      >
        <ToTopIcon />
      </button>
      <button
        type="button"
        onClick={() => onOpen(job.id)}
        aria-label={`Edit ${name}`}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg p-1.5 text-left hover:bg-ink-800"
      >
        <span className="w-7 shrink-0 text-right text-xs text-muted tabular-nums">
          {position}
        </span>
        <span className="h-10 w-18 shrink-0 overflow-hidden rounded-sm bg-ink-800">
          {thumbnail && (
            <img
              src={thumbnail}
              alt=""
              width={72}
              height={40}
              draggable={false}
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
        <span className="hidden w-14 shrink-0 justify-end text-xs text-muted sm:flex">
          {job.looked_up ? (
            <span className="transition-opacity duration-500 starting:opacity-0">
              {PRESET_LABELS[quality] ?? quality}
            </span>
          ) : (
            <span
              title="Its qualities are looked up shortly"
              className="h-2 w-9 rounded-full bg-ink-800"
            />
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
