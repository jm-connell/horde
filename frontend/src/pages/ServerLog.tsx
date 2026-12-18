import { memo, useEffect, useState } from "react";
import { describeError } from "../apiErrors";
import { SERVER_LOG_DOWNLOAD_URL } from "../api/system";
import { button } from "../components/buttons";
import { ChevronIcon, CloseIcon, DownloadIcon } from "../components/icons";
import LoadingIndicator from "../components/LoadingIndicator";
import { useServerLog } from "../queries/serverLog";
import type { ServerLogEntry, ServerLogLevel } from "../types";
import { CHIP, CHIP_ACTIVE } from "./settings/constants";
import { Toggle } from "./settings/ui";

const LEVELS: { value: ServerLogLevel; label: string }[] = [
  { value: "DEBUG", label: "Everything" },
  { value: "INFO", label: "Info" },
  { value: "WARNING", label: "Warnings" },
  { value: "ERROR", label: "Errors" },
];

const LEVEL_CLASS: Record<string, string> = {
  DEBUG: "text-muted",
  INFO: "text-gray-300",
  WARNING: "text-warning",
  ERROR: "text-danger",
  CRITICAL: "text-danger",
};

const SEARCH_DEBOUNCE_MS = 300;
/** Scrolled less than this, the list is "at the top" and new lines show at once. */
const TOP_SLACK_PX = 64;
/** Lines followed since the list was read before it starts over from the newest. */
const MAX_ADDED_LINES = 5_000;

function two(n: number): string {
  return String(n).padStart(2, "0");
}

/** 22:41:03.512, with the day in front when it is not today. */
function clock(at: Date): string {
  const time = `${two(at.getHours())}:${two(at.getMinutes())}:${two(
    at.getSeconds()
  )}.${String(at.getMilliseconds()).padStart(3, "0")}`;
  if (at.toDateString() === new Date().toDateString()) return time;
  const day = at.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
  return `${day} ${time}`;
}

/** `app.services.live.sessions` reads as `live.sessions`. */
function shortLogger(name: string): string {
  return name.replace(/^app\.(services\.)?/, "");
}

const LogLine = memo(function LogLine({
  line,
  onRequest,
  onJob,
}: {
  line: ServerLogEntry;
  onRequest: (id: string) => void;
  onJob: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const at = new Date(line.ts);
  const failed = line.level === "ERROR" || line.level === "CRITICAL";
  return (
    <li
      className={`px-3 py-1.5 font-mono text-xs leading-5 hover:bg-ink-800/60 ${
        failed ? "bg-danger/5" : ""
      }`}
    >
      <div className="flex flex-wrap items-baseline gap-x-3">
        <time
          dateTime={line.ts}
          title={at.toLocaleString()}
          className="shrink-0 tabular-nums text-muted"
        >
          {clock(at)}
        </time>
        <span
          className={`w-14 shrink-0 font-semibold ${
            LEVEL_CLASS[line.level] ?? "text-gray-300"
          }`}
        >
          {line.level}
        </span>
        <span
          className="min-w-0 max-w-full shrink-0 truncate text-muted sm:max-w-[14rem]"
          title={line.logger}
        >
          {shortLogger(line.logger)}
        </span>
        <span className="min-w-0 basis-full whitespace-pre-wrap text-gray-200 [overflow-wrap:anywhere] sm:basis-0 sm:flex-1">
          {line.message}
        </span>
        {(line.request_id || line.job_id || line.exc_info) && (
          <span className="flex shrink-0 items-center gap-3">
            {line.job_id && (
              <button
                type="button"
                onClick={() => onJob(line.job_id ?? "")}
                title={`Show only job ${line.job_id}`}
                aria-label={`Show only job ${line.job_id}`}
                className="text-muted hover:text-accent"
              >
                {line.job_id}
              </button>
            )}
            {line.request_id && (
              <button
                type="button"
                onClick={() => onRequest(line.request_id ?? "")}
                title={`Show only request ${line.request_id}`}
                aria-label={`Show only request ${line.request_id}`}
                className="text-muted hover:text-accent"
              >
                req {line.request_id.slice(0, 8)}
              </button>
            )}
            {line.exc_info && (
              <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                aria-expanded={open}
                className="inline-flex items-center gap-1 text-gray-300 hover:text-accent"
              >
                Traceback
                <ChevronIcon
                  className={`h-3 w-3 transition-transform ${
                    open ? "" : "-rotate-90"
                  }`}
                />
              </button>
            )}
          </span>
        )}
      </div>
      {open && line.exc_info && (
        <pre className="mt-1.5 overflow-x-auto rounded-lg bg-ink-950 p-3 text-gray-300">
          {line.exc_info}
        </pre>
      )}
    </li>
  );
});

/** A filter on one request or job, with the button that removes it. */
function IdFilter({
  label,
  id,
  clearLabel,
  onClear,
}: {
  label: string;
  id: string;
  clearLabel: string;
  onClear: () => void;
}) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-ink-800 py-1 pl-3 pr-1.5 text-xs text-gray-200">
      {label} <span className="font-mono">{id}</span>
      <button
        type="button"
        onClick={onClear}
        aria-label={clearLabel}
        className="rounded-full p-1 text-muted hover:text-accent"
      >
        <CloseIcon className="h-3 w-3" />
      </button>
    </span>
  );
}

/** Whether the window is scrolled to (near) the top. */
function useAtTop(): boolean {
  const [atTop, setAtTop] = useState(true);
  useEffect(() => {
    const check = () => setAtTop(window.scrollY < TOP_SLACK_PX);
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, []);
  return atTop;
}

/**
 * The server log for the administrator: what Horde logs (its own debug detail
 * and one line per request with its timings), newest first, kept across
 * restarts. Follows new lines while it is on and the list is at the top.
 */
export default function ServerLog() {
  const [level, setLevel] = useState<ServerLogLevel>("DEBUG");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [requestId, setRequestId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [follow, setFollow] = useState(true);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setQ(text.trim()),
      SEARCH_DEBOUNCE_MS
    );
    return () => window.clearTimeout(timer);
  }, [text]);

  const log = useServerLog({ level, q, requestId, jobId }, follow);
  const { lines, added, restart } = log;

  // Reading further down: the list holds still and new lines wait above it.
  const atTop = useAtTop();
  const newest = lines[0]?.seq ?? 0;
  const [heldAt, setHeldAt] = useState<number | null>(null);
  useEffect(() => {
    setHeldAt((held) => (atTop ? null : (held ?? newest)));
  }, [atTop, newest]);
  // New filters list from the newest line: back to the top, nothing held.
  useEffect(() => {
    window.scrollTo({ top: 0 });
    setHeldAt(null);
  }, [level, q, requestId, jobId]);
  // Followed for long, the list would only grow: start again from the newest
  // lines (only at the top, where that changes nothing in view).
  useEffect(() => {
    if (atTop && added > MAX_ADDED_LINES) restart();
  }, [atTop, added, restart]);
  const cut =
    heldAt === null ? 0 : lines.findIndex((line) => line.seq <= heldAt);
  const shown = cut > 0 ? lines.slice(cut) : lines;
  const waiting = cut > 0 ? cut : 0;

  const filtered =
    q !== "" || requestId !== null || jobId !== null || level !== "DEBUG";

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-100">Server log</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            What Horde logs, newest first: its own debug detail and one line per
            request with how long it took. Kept across restarts (about the last
            50 MB). Password reset codes are only in the container&apos;s log.
          </p>
        </div>
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-sm text-gray-300">
            <Toggle checked={follow} onChange={() => setFollow((v) => !v)} />
            Follow new lines
          </label>
          <a
            href={SERVER_LOG_DOWNLOAD_URL}
            download
            className={`${button("secondary", "sm")} inline-flex items-center gap-1.5`}
          >
            <DownloadIcon className="h-4 w-4" />
            Download
          </a>
        </div>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Lowest level shown"
          className="flex gap-1"
        >
          {LEVELS.map((option) => (
            <button
              key={option.value}
              type="button"
              aria-pressed={level === option.value}
              onClick={() => setLevel(option.value)}
              className={level === option.value ? CHIP_ACTIVE : CHIP}
            >
              {option.label}
            </button>
          ))}
        </div>
        <input
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Filter: text, logger, request or job ID"
          aria-label="Filter the log"
          className="ui-panel w-full rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-gray-100 outline-hidden placeholder:text-muted focus:border-accent sm:w-80"
        />
        {requestId && (
          <IdFilter
            label="Request"
            id={requestId}
            clearLabel="Show every request"
            onClear={() => setRequestId(null)}
          />
        )}
        {jobId && (
          <IdFilter
            label="Job"
            id={jobId}
            clearLabel="Show every job"
            onClear={() => setJobId(null)}
          />
        )}
        <span className="ml-auto text-xs tabular-nums text-muted">
          {lines.length.toLocaleString()} lines
        </span>
      </div>

      {waiting > 0 && (
        <button
          type="button"
          onClick={() => window.scrollTo({ top: 0 })}
          className="fixed left-1/2 top-20 z-30 -translate-x-1/2 rounded-full bg-accent px-4 py-1.5 text-sm font-medium text-on-accent shadow-lg hover:bg-accent-soft"
        >
          {waiting === 1
            ? "1 new line"
            : `${waiting.toLocaleString()} new lines`}
        </button>
      )}

      <div className="ui-panel overflow-hidden rounded-xl bg-ink-900 ring-1 ring-ink-700">
        {log.isLoading ? (
          <LoadingIndicator label="Reading the log" className="py-16" />
        ) : log.error && lines.length === 0 ? (
          <p className="px-4 py-8 text-sm text-danger">
            {describeError(log.error, "Could not read the server log")}
          </p>
        ) : lines.length === 0 ? (
          <p className="px-4 py-8 text-sm text-muted">
            {filtered ? "No line matches." : "Nothing has been logged yet."}
          </p>
        ) : (
          <>
            <ol
              aria-label="Server log, newest first"
              className="divide-y divide-ink-800"
            >
              {shown.map((line) => (
                <LogLine
                  key={line.seq}
                  line={line}
                  onRequest={setRequestId}
                  onJob={setJobId}
                />
              ))}
            </ol>
            <div className="flex justify-center border-t border-ink-800 px-4 py-3">
              {log.hasOlder ? (
                <button
                  type="button"
                  onClick={log.loadOlder}
                  disabled={log.loadingOlder}
                  className={button("secondary", "sm")}
                >
                  {log.loadingOlder ? "Reading…" : "Load older lines"}
                </button>
              ) : (
                <p className="text-xs text-muted">
                  That is where the kept log starts.
                </p>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
