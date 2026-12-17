import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import OverlayScrollThumb from "../../components/OverlayScrollThumb";
import type { ActivityTask, SystemActivity } from "../../types";
import RollingNumber from "../../components/RollingNumber";
import { percentText } from "../../components/rollingNumber";

const RECENT_MAX = 50;

const GROUP_LABELS: Record<string, string> = {
  media: "Media",
  download: "Download",
  ai: "AI",
  index: "Channels",
  library: "Library",
};

const QUEUED_LABELS: Record<string, string> = {
  sprites: "seek previews",
  ai: "AI jobs",
  catalog: "channel video lists",
  download: "downloads",
};

function formatElapsed(startedAt: number, finishedAt?: number | null): string {
  const end = finishedAt ?? Date.now() / 1000;
  const sec = Math.max(0, Math.floor(end - startedAt));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  if (m < 60) return `${m}m ${s}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function EngineChip({ engine }: { engine: string | null | undefined }) {
  if (!engine) return null;
  return (
    <span className="rounded-sm bg-ink-800 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wide text-warning">
      {engine}
    </span>
  );
}

function GroupBadge({ group }: { group: string }) {
  return (
    <span className="rounded-sm bg-ink-800 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-gray-400">
      {GROUP_LABELS[group] || group}
    </span>
  );
}

function ProgressBar({
  done,
  total,
}: {
  done: number | null | undefined;
  total: number | null | undefined;
}) {
  if (total == null || total <= 0 || done == null) return null;
  const pct = Math.max(0, Math.min(100, Math.round((done / total) * 100)));
  return (
    <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-ink-800">
      <div
        className="h-full w-full rounded-full bg-sky-500/80 transition-transform duration-500 ease-linear"
        style={{ transform: `translateX(${pct - 100}%)` }}
      />
    </div>
  );
}

function RunningRow({ task, now }: { task: ActivityTask; now: number }) {
  return (
    <li className="rounded-md border border-ink-700/80 bg-ink-900/40 px-2.5 py-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <GroupBadge group={task.group} />
            <EngineChip engine={task.engine} />
            <span className="text-sm font-medium text-gray-100">
              {task.label}
            </span>
          </div>
          {task.detail && (
            <p className="mt-0.5 truncate text-xs text-gray-300">
              {task.detail}
            </p>
          )}
          {task.reason && (
            <p className="mt-0.5 text-xs text-muted">{task.reason}</p>
          )}
        </div>
        <div className="shrink-0 text-right text-xs tabular-nums text-gray-400">
          {formatElapsed(task.started_at, now / 1000)}
          {task.total != null && task.done != null && (
            <div className="text-muted">
              {task.done}/{task.total}
            </div>
          )}
        </div>
      </div>
      <ProgressBar done={task.done} total={task.total} />
    </li>
  );
}

function RecentRow({ task }: { task: ActivityTask }) {
  const failed = task.status === "failed";
  const cancelled = task.status === "cancelled";
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 py-1.5 text-xs">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <GroupBadge group={task.group} />
          <EngineChip engine={task.engine} />
          <span
            className={
              failed
                ? "text-danger"
                : cancelled
                  ? "text-muted"
                  : "text-gray-300"
            }
          >
            {task.label}
          </span>
        </div>
        {task.detail && (
          <p className="mt-0.5 truncate text-muted">{task.detail}</p>
        )}
        {failed && task.error && (
          <p className="mt-0.5 text-danger">{task.error}</p>
        )}
      </div>
      <div className="shrink-0 text-right tabular-nums text-muted">
        {formatElapsed(task.started_at, task.finished_at)}
        <div
          className={
            failed ? "text-danger" : cancelled ? "text-muted" : "text-success"
          }
        >
          {task.status}
        </div>
      </div>
    </li>
  );
}

export default function BackgroundActivity({
  activity,
}: {
  activity: SystemActivity | null;
}) {
  const recentScrollRef = useRef<HTMLUListElement>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  if (!activity) {
    return <p className="text-sm text-muted">Loading activity…</p>;
  }

  const running = activity.running ?? [];
  const recent = (activity.recent ?? []).slice(0, RECENT_MAX);
  const queued = activity.queued ?? {};
  const queuedEntries = Object.entries(queued).filter(([, n]) => n > 0);
  const cpu =
    activity.cpu_percent != null ? Math.round(activity.cpu_percent) : null;
  const ffmpegRunning = running.filter((t) => t.engine === "ffmpeg").length;

  let summary: ReactNode;
  if (running.length === 0 && queuedEntries.length === 0) {
    summary = "Idle — nothing running";
  } else {
    const parts: ReactNode[] = [];
    if (running.length) {
      parts.push(
        `${running.length} task${running.length === 1 ? "" : "s"} running`
      );
    }
    if (cpu != null) {
      parts.push(
        <>
          CPU <RollingNumber value={cpu} format={percentText} />
        </>
      );
    }
    if (ffmpegRunning) {
      parts.push(`${ffmpegRunning} ffmpeg${ffmpegRunning === 1 ? "" : "s"}`);
    }
    summary = parts.map((part, i) => (
      <Fragment key={i}>
        {i > 0 && " · "}
        {part}
      </Fragment>
    ));
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-gray-200">{summary}</p>

      {queuedEntries.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {queuedEntries.map(([kind, n]) => (
            <span
              key={kind}
              className="rounded-full border border-ink-700 bg-ink-900/50 px-2 py-0.5 text-[11px] text-gray-400"
            >
              {n} queued {QUEUED_LABELS[kind] || kind}
            </span>
          ))}
        </div>
      )}

      {running.length > 0 ? (
        <ul className="space-y-2">
          {running.map((task) => (
            <RunningRow key={task.id} task={task} now={now} />
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted">
          When Horde runs ffmpeg, downloads, AI jobs, or folder scans, they show
          up here with why they started.
        </p>
      )}

      {recent.length > 0 && (
        <div className="border-t border-ink-800 pt-3">
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">
            Recent activity
          </p>
          <div className="group isolate relative">
            <ul
              ref={recentScrollRef}
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be keyboard-focusable (axe scrollable-region-focusable)
              tabIndex={0}
              className="horde-meta-scrollbar max-h-88 divide-y divide-ink-800/80 overflow-y-auto overscroll-contain"
              aria-label="Recent activity"
            >
              {recent.map((task) => (
                <RecentRow key={`${task.id}-${task.finished_at}`} task={task} />
              ))}
            </ul>
            <OverlayScrollThumb
              scrollRef={recentScrollRef}
              revision={recent
                .map((task) => `${task.id}-${task.finished_at}`)
                .join(",")}
            />
          </div>
        </div>
      )}
    </div>
  );
}
