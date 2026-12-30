import {
  Fragment,
  memo,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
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
import ThemedSelect from "../../components/ThemedSelect";
import { withHeadings } from "./upNextRows";
import {
  defaultPresetFor,
  jobQualityOptions,
  PRESET_LABELS,
  PRESET_ORDER,
} from "../../presets";
import {
  formatDuration,
  formatRelative,
  formatViewCount,
  youtubeListThumbnailUrl,
} from "../../utils";

/** With more waiting downloads than this, they fold into the Up next list. */
export const UP_NEXT_FOLD = 10;
export const UP_NEXT_TOGGLE_ID = "up-next-toggle";

const PRESET_OPTIONS = PRESET_ORDER.map((value) => ({
  value,
  label: PRESET_LABELS[value] ?? value,
}));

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
  const {
    cancelJob,
    cancelWaiting,
    changeJobQuality,
    changeWaitingQuality,
    moveJob,
  } = useDownloads();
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

  const rows = withHeadings(jobs, opened);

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
        <div className="flex items-center justify-between gap-3 border-t border-ink-700 px-4 py-2 text-xs text-muted">
          {isAdmin
            ? "Max resolution of all waiting"
            : "Max resolution of yours"}
          <ThemedSelect
            aria-label="Max resolution of all waiting"
            placeholder="Change all…"
            size="compact"
            align="right"
            value=""
            options={PRESET_OPTIONS}
            onChange={(preset) => void changeWaitingQuality(preset)}
          />
        </div>
      )}
      {open && (
        // Rendered only while open: a whole channel can be thousands of rows.
        <ul
          id={listId}
          aria-label="Up next"
          className="max-h-96 overflow-y-auto border-t border-ink-700 p-2"
          style={
            { "--place": `${String(jobs.length).length}ch` } as CSSProperties
          }
        >
          {rows.map(({ job, position, heading, grouped }) => (
            <Fragment key={job.id}>
              {heading && (
                <li
                  role="presentation"
                  className="sticky -top-2 z-10 flex items-baseline gap-2 bg-ink-900 px-2 py-2 text-xs"
                >
                  <span className="truncate font-medium text-gray-200">
                    {heading.channel}
                  </span>
                  <span className="shrink-0 text-muted">
                    {heading.count.toLocaleString("en-US")} videos
                  </span>
                </li>
              )}
              <UpNextRow
                job={job}
                live={progress[job.id]}
                position={position}
                showChannel={!grouped}
                dropTarget={dragOver === job.id}
                onOpen={onOpen}
                onCancel={cancelJob}
                onMove={moveJob}
                onQuality={changeJobQuality}
                onDragStart={startDrag}
                onDragOver={dragOverRow}
                onDrop={dropOn}
                onDragEnd={endDrag}
              />
            </Fragment>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A detail that is still looked up: a line with the download bar's light. */
function Pending({ className }: { className: string }) {
  return (
    <span
      data-horde="pending-detail"
      className={`relative block h-1.5 overflow-hidden rounded-full bg-ink-700 ${className}`}
    >
      <span className="absolute inset-0 animate-[horde-search-sheen_1.8s_ease-in-out_infinite] bg-gradient-to-r from-transparent from-25% via-accent/50 to-transparent to-75% motion-reduce:hidden" />
    </span>
  );
}

// Memoized, and given its callbacks: with useDownloads() in here, every progress
// tick of the running download would redraw every row.
const UpNextRow = memo(function UpNextRow({
  job,
  live,
  position,
  showChannel,
  dropTarget,
  onOpen,
  onCancel,
  onMove,
  onQuality,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  job: DownloadJob;
  live?: ProgressEvent;
  position: number;
  showChannel: boolean;
  dropTarget: boolean;
  onOpen: (id: number) => void;
  onCancel: (id: number) => Promise<void>;
  onMove: (id: number, afterId: number | null) => Promise<void>;
  onQuality: (id: number, preset: string) => Promise<unknown>;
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
  const available = job.available_presets ?? [];
  // A cap means "up to": say what this video gets, once that is known.
  const quality = defaultPresetFor(job.quality_preset || "best", available);
  const qualityKnown = job.looked_up || quality !== "best";
  const facts = [
    showChannel && channel,
    formatRelative(job.posted_at ?? null),
    formatViewCount(job.view_count ?? null),
    job.duration_sec ? formatDuration(job.duration_sec) : null,
  ].filter((fact): fact is string => !!fact);
  const [picking, setPicking] = useState(false);
  const pickerRef = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (picking) pickerRef.current?.querySelector("button")?.focus();
  }, [picking]);

  const cancel = async () => {
    const ok = await confirm({
      title: "Cancel this download?",
      body: name,
      confirmLabel: "Cancel download",
      cancelLabel: "Keep downloading",
      danger: true,
    });
    if (ok) await onCancel(job.id);
  };

  return (
    // Rows out of view are not laid out, so thousands stay quick to scroll.
    <li
      onDragOver={(event) => onDragOver(event, job.id)}
      onDrop={(event) => onDrop(event, job.id)}
      className={`flex scroll-mt-8 items-center rounded-lg transition-[opacity,translate] duration-300 ease-fluid starting:translate-y-1 starting:opacity-0 motion-reduce:starting:translate-y-0 [contain-intrinsic-size:auto_3.25rem] [content-visibility:auto] ${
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
      {/* The button lies under the row, the quality picker on top of it. */}
      <div className="relative flex min-w-0 flex-1 items-center gap-2 rounded-lg py-1.5 pr-1 hover:bg-ink-800 sm:gap-3 sm:px-1.5">
        <button
          type="button"
          onClick={() => onOpen(job.id)}
          aria-label={`Edit ${name}`}
          className="absolute inset-0 rounded-lg"
        />
        {/* As wide as the longest number. Phones have no room for a column. */}
        <span className="hidden w-(--place) shrink-0 text-right text-xs text-muted tabular-nums sm:block">
          {position}
        </span>
        <span className="relative h-10 w-18 shrink-0 overflow-hidden rounded-sm bg-ink-800">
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
          <span className="absolute bottom-0 left-0 rounded-tr-sm bg-black/75 px-1 text-[10px] leading-4 text-gray-200 tabular-nums sm:hidden">
            {position}
          </span>
        </span>
        <span className="min-w-0 flex-1">
          {title || job.looked_up ? (
            <span className="block truncate text-sm text-gray-200">{name}</span>
          ) : (
            <Pending className="my-1.5 w-40 max-w-full" />
          )}
          <span className="flex h-5 items-center gap-2 text-xs text-muted">
            {/* One line of whole facts: what does not fit wraps out of sight. */}
            <span className="flex h-4 min-w-0 flex-1 flex-wrap gap-x-1.5 overflow-hidden">
              {facts.map((fact) => (
                <span
                  key={fact}
                  className="max-w-full truncate not-first:before:mr-1.5 not-first:before:content-['·']"
                >
                  {fact}
                </span>
              ))}
            </span>
            {!qualityKnown ? (
              <Pending className="w-9 shrink-0" />
            ) : picking ? (
              <span ref={pickerRef} className="relative shrink-0">
                <ThemedSelect
                  aria-label="Max resolution"
                  size="compact"
                  defaultOpen
                  value={quality}
                  options={jobQualityOptions(available, quality, [
                    ...PRESET_ORDER,
                  ]).map((p) => ({ value: p, label: PRESET_LABELS[p] ?? p }))}
                  onChange={(preset) => {
                    setPicking(false);
                    onQuality(job.id, preset).catch(() => undefined);
                  }}
                />
              </span>
            ) : (
              <button
                type="button"
                onClick={() => setPicking(true)}
                aria-label={`Max resolution of ${name}: ${PRESET_LABELS[quality] ?? quality}`}
                className="relative flex shrink-0 items-center gap-0.5 rounded-sm px-1 py-0.5 transition-opacity duration-500 hover:bg-ink-700 hover:text-gray-200 starting:opacity-0"
              >
                {PRESET_LABELS[quality] ?? quality}
                <ChevronIcon className="hidden h-3 w-3 sm:block" />
              </button>
            )}
          </span>
        </span>
      </div>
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
