import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { describeError } from "../apiErrors";
import { Link } from "react-router-dom";
import { api, ApiError, PROXY_TOO_LARGE } from "../api";
import LoadingIndicator from "../components/LoadingIndicator";
import VideoEditForm from "../components/VideoEditForm";
import { useConfirm } from "../context/ConfirmContext";
import { useToast } from "../context/ToastContext";
import type {
  DuplicateGroup,
  ImportSuggestion,
  ReviewItem,
  Video,
} from "../types";
import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "../queries/keys";
import {
  deleteErrorMessage,
  useAfterDelete,
  useTrashRetentionDays,
} from "../queries/trash";
import {
  deleteConfirmCopy,
  retentionSentence,
  trashEnabled,
  videoCount,
} from "../trash";
import { formatSize } from "../utils";

import { getJson, setJson } from "../storage";
import { ChevronIcon, CloseIcon } from "../components/icons";
import { button } from "../components/buttons";
import { withBase } from "../basePath";
const VIDEO_ACCEPT =
  ".mp4,.mkv,.webm,.m4v,.mov,video/mp4,video/webm,video/x-matroska,video/quicktime";
const VIDEO_EXTS = new Set([".mp4", ".mkv", ".webm", ".m4v", ".mov"]);
const DISMISSED_DUPES_KEY = "horde.dismissedDuplicateGroups";
// Each form grabs frames from its video; a migrated archive can queue thousands.
const FORMS_PER_PAGE = 20;

const SOURCE_LABELS: Record<string, string> = {
  info_json: "yt-dlp .info.json",
  nfo: ".nfo file",
  path: "folder and file name",
  youtube: "YouTube",
};

/** True when approving would not need anything typed in. */
function isReady(item: ReviewItem): boolean {
  const s = item.suggestion;
  return Boolean((item.channel || s?.channel) && (s?.title || item.title));
}

function isYoutubeUrl(raw: string | null | undefined): boolean {
  if (!raw) return false;
  try {
    const host = new URL(raw).hostname.toLowerCase();
    return host === "youtube.com" || host.endsWith(".youtube.com");
  } catch {
    return false;
  }
}

function hasYoutubeSource(item: ReviewItem): boolean {
  return (
    /\[[A-Za-z0-9_-]{11}\]/.test(item.file_path) ||
    isYoutubeUrl(item.source_url) ||
    isYoutubeUrl(item.suggestion?.source_url)
  );
}

// What a failed lookup says about the files after it. "file": only this one
// (removed, private, members-only, no id). "stop": every later one would fail
// too (no internet, YouTube blocking the server, a limit, the session).
// "unclear": yt-dlp could not say; a few in a row stop the run as well.
const PER_FILE_ERROR_KINDS = new Set(["unavailable", "cookies", "members"]);
const SYSTEMIC_ERROR_KINDS = new Set(["network", "bot", "pot", "rate_limit"]);
const UNCLEAR_FAILURES_TO_STOP = 3;

function lookupFailure(err: unknown): "file" | "unclear" | "stop" {
  if (!(err instanceof ApiError)) return "stop";
  if (err.status === 404 || err.status === 409) return "file";
  if (err.status !== 400) return "stop";
  const kind = err.errorKind ?? "";
  if (PER_FILE_ERROR_KINDS.has(kind)) return "file";
  return SYSTEMIC_ERROR_KINDS.has(kind) ? "stop" : "unclear";
}

function verdictLabel(group: DuplicateGroup): string | null {
  if (group.match_type === "youtube_id") return "Same YouTube ID";
  if (group.ai_error && !group.ai_verdict) return "AI unavailable";
  if (!group.ai_verdict) return null;
  const conf =
    group.ai_confidence != null
      ? ` (${Math.round(group.ai_confidence * 100)}%)`
      : "";
  const label =
    group.ai_verdict === "same"
      ? "Likely same"
      : group.ai_verdict === "similar"
        ? "Similar"
        : "Probably different";
  return `${label}${conf}`;
}

function duplicateGroupKey(group: DuplicateGroup): string {
  return group.videos
    .map((v) => v.id)
    .sort((a, b) => a - b)
    .join("-");
}

function loadDismissedDupes(): Set<string> {
  const parsed = getJson(
    DISMISSED_DUPES_KEY,
    (v): v is unknown[] => Array.isArray(v),
    []
  );
  return new Set(parsed.filter((x): x is string => typeof x === "string"));
}

function saveDismissedDupes(keys: Set<string>) {
  setJson(DISMISSED_DUPES_KEY, [...keys]);
}

function isVideoFile(file: File): boolean {
  const name = file.name.toLowerCase();
  const dot = name.lastIndexOf(".");
  if (dot < 0) return false;
  return VIDEO_EXTS.has(name.slice(dot));
}

interface UploadItem {
  id: string;
  name: string;
  size: number;
  pct: number;
  status: "queued" | "uploading" | "done" | "error";
  error?: string;
  /** The reverse proxy refused it, not Horde. */
  byProxy?: boolean;
}

export default function Import() {
  const { can, isAdmin } = useAuth();
  const { showToast, showError } = useToast();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const retentionDays = useTrashRetentionDays();
  const afterDelete = useAfterDelete();
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [shownForms, setShownForms] = useState(FORMS_PER_PAGE);
  const [lookups, setLookups] = useState<Record<number, ImportSuggestion>>({});
  const [lookingUp, setLookingUp] = useState<number | null>(null);
  const [approving, setApproving] = useState(false);
  const readyCount = useMemo(() => items.filter(isReady).length, [items]);
  // Files YouTube could not find on this visit; another run would only fail again.
  const [notOnYoutube, setNotOnYoutube] = useState<ReadonlySet<number>>(
    () => new Set()
  );
  const fetchable = useMemo(
    () =>
      items.filter(
        (i) => !isReady(i) && hasYoutubeSource(i) && !notOnYoutube.has(i.id)
      ),
    [items, notOnYoutube]
  );
  const [fetching, setFetching] = useState<{
    done: number;
    total: number;
    stopping?: boolean;
  } | null>(null);
  const stopFetchRef = useRef(false);
  const [groups, setGroups] = useState<DuplicateGroup[]>([]);
  const [dismissedDupes, setDismissedDupes] = useState<Set<string>>(() =>
    loadDismissedDupes()
  );
  const [loading, setLoading] = useState(true);
  const [showDuplicates, setShowDuplicates] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [scanning, setScanning] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const uploadingRef = useRef(false);
  const scanningRef = useRef(false);

  const visibleGroups = useMemo(
    () => groups.filter((g) => !dismissedDupes.has(duplicateGroupKey(g))),
    [groups, dismissedDupes]
  );

  const dismissGroup = (group: DuplicateGroup) => {
    const key = duplicateGroupKey(group);
    setDismissedDupes((prev) => {
      const next = new Set(prev);
      next.add(key);
      saveDismissedDupes(next);
      return next;
    });
  };

  const keepVideo = async (group: DuplicateGroup, keep: Video) => {
    const others = group.videos.filter((v) => v.id !== keep.id);
    const ok = await confirm({
      title: "Keep this file?",
      body: (
        <>
          <p className="wrap-break-word">
            Keep &ldquo;{keep.title}&rdquo; and{" "}
            {trashEnabled(retentionDays)
              ? "move to the trash"
              : "permanently delete"}{" "}
            {others.length} other file{others.length === 1 ? "" : "s"}:
          </p>
          <ul className="mt-2 max-h-32 list-disc space-y-0.5 overflow-y-auto pl-5 text-gray-400">
            {others.map((v) => (
              <li key={v.id} className="wrap-break-word">
                {v.title}
              </li>
            ))}
          </ul>
          {trashEnabled(retentionDays) ? (
            <p className="mt-2">{retentionSentence(retentionDays)}</p>
          ) : null}
        </>
      ),
      confirmLabel: trashEnabled(retentionDays)
        ? others.length === 1
          ? "Move other file to trash"
          : `Move ${others.length} files to trash`
        : others.length === 1
          ? "Delete other file"
          : `Delete ${others.length} files`,
      danger: true,
    });
    if (!ok) return;
    const trashed: number[] = [];
    try {
      for (const v of others) {
        trashed.push(...(await api.deleteVideo(v.id, true)).trashEntryIds);
      }
      afterDelete(
        trashed,
        trashed.length
          ? `Kept “${keep.title}”, moved ${videoCount(trashed.length)} to the trash`
          : `Kept “${keep.title}”`,
        () => load({ silent: true })
      );
      load({ silent: true });
    } catch (err) {
      if (trashed.length) {
        afterDelete(
          trashed,
          `Moved ${videoCount(trashed.length)} to the trash`,
          () => load({ silent: true })
        );
        load({ silent: true });
      }
      showError(deleteErrorMessage(err, "Could not delete duplicate(s)"));
    }
  };

  const deleteVideoFile = async (v: Video) => {
    const copy = deleteConfirmCopy(retentionDays, { count: 1, title: v.title });
    const ok = await confirm({
      title: copy.title,
      body: copy.body,
      confirmLabel: copy.confirmLabel,
      danger: true,
    });
    if (!ok) return;
    try {
      const { trashEntryIds } = await api.deleteVideo(v.id, true);
      load({ silent: true });
      afterDelete(
        trashEntryIds,
        trashEntryIds.length
          ? `Moved “${v.title}” to the trash`
          : `Deleted “${v.title}”`,
        () => load({ silent: true })
      );
    } catch (err) {
      showError(deleteErrorMessage(err));
    }
  };

  // Reloads after an action are silent: showing the spinner would unmount every
  // form and drop what was typed into the ones not saved yet.
  const load = useCallback(
    (opts?: { silent?: boolean }) => {
      if (!opts?.silent) setLoading(true);
      Promise.all([
        api.listReview().catch(() => [] as ReviewItem[]),
        api.listDuplicateGroups().catch(() => [] as DuplicateGroup[]),
      ])
        .then(([review, dupes]) => {
          setItems(review);
          setGroups(dupes);
          // The nav badge reads the same count; no need for it to ask again.
          queryClient.setQueryData(queryKeys.review.count, review.length);
        })
        .finally(() => {
          if (!opts?.silent) setLoading(false);
        });
    },
    [queryClient]
  );

  const approveAllReady = async () => {
    const ok = await confirm({
      title: `Approve ${videoCount(readyCount)}?`,
      body: (
        <p>
          Every file whose title and channel Horde could read from its folder,
          file name or sidecar files joins the library as suggested. Files stay
          where they are on disk. Files without a channel stay here.
        </p>
      ),
      confirmLabel: "Approve",
    });
    if (!ok) return;
    setApproving(true);
    let total = 0;
    try {
      // The server approves a batch per call; keep going until none are left.
      for (;;) {
        const res = await api.approveSuggested();
        total += res.approved;
        if (res.approved === 0 || res.remaining === 0) break;
      }
      showToast(`Approved ${videoCount(total)}`);
    } catch (err) {
      showError(`Could not approve: ${describeError(err)}`);
    } finally {
      setApproving(false);
      void queryClient.invalidateQueries({ queryKey: queryKeys.videos.all });
      load({ silent: true });
    }
  };

  const fetchAllFromYoutube = async () => {
    const ids = fetchable.map((i) => i.id);
    // Reset before asking: leaving the page while the dialog is open sets it.
    stopFetchRef.current = false;
    const ok = await confirm({
      title: `Fetch ${videoCount(ids.length)} from YouTube?`,
      body: (
        <p>
          Horde looks up each file&rsquo;s YouTube id, one at a time, and
          approves it with the title, channel, date, description and tags
          YouTube has. That takes a few seconds per file, so keep this page
          open. Files stay where they are on disk. Files YouTube cannot find
          stay here.
        </p>
      ),
      confirmLabel: "Fetch and approve",
    });
    if (!ok || stopFetchRef.current) return;
    setFetching({ done: 0, total: ids.length });
    let approved = 0;
    let failed = 0;
    let unclearInARow = 0;
    let stoppedBy: unknown = null;
    const notFound: number[] = [];
    for (const id of ids) {
      if (stopFetchRef.current) break;
      try {
        const res = await api.approveFromYoutube(id);
        if (res.approved) {
          approved += 1;
          unclearInARow = 0;
        } else {
          failed += 1;
          notFound.push(id);
        }
      } catch (err) {
        failed += 1;
        const failure = lookupFailure(err);
        if (failure === "file") {
          notFound.push(id);
        } else if (
          failure === "stop" ||
          ++unclearInARow >= UNCLEAR_FAILURES_TO_STOP
        ) {
          stoppedBy = err;
          break;
        }
      }
      setFetching((prev) => prev && { ...prev, done: prev.done + 1 });
    }
    setFetching(null);
    setNotOnYoutube((prev) => new Set([...prev, ...notFound]));
    if (stoppedBy) {
      showError(
        `Approved ${videoCount(approved)}, then stopped: ${describeError(stoppedBy)}`
      );
    } else {
      showToast(
        failed
          ? `Approved ${videoCount(approved)}. ${videoCount(failed)} could not be looked up and stay here.`
          : `Approved ${videoCount(approved)}`
      );
    }
    void queryClient.invalidateQueries({ queryKey: queryKeys.videos.all });
    load({ silent: true });
  };

  // Leaving the page ends a bulk lookup after the file it is on.
  useEffect(
    () => () => {
      stopFetchRef.current = true;
    },
    []
  );

  const lookUp = async (item: ReviewItem) => {
    setLookingUp(item.id);
    try {
      const found = await api.lookupOnYoutube(item.id);
      setLookups((prev) => ({ ...prev, [item.id]: found }));
    } catch (err) {
      showError(`Could not look it up: ${describeError(err)}`);
    } finally {
      setLookingUp(null);
    }
  };

  const scanForNewFiles = async () => {
    if (scanningRef.current) return;
    scanningRef.current = true;
    setScanning(true);
    try {
      const result = await api.scanImport();
      const n = result.added + result.requeued;
      showToast(
        n === 0
          ? "No new files found"
          : `Added ${n} file${n === 1 ? "" : "s"} to the import queue`
      );
      load({ silent: true });
    } catch {
      showError("Could not scan for new files");
    } finally {
      scanningRef.current = false;
      setScanning(false);
    }
  };

  useEffect(() => {
    load();
  }, [load]);

  const processFiles = useCallback(
    async (files: File[]) => {
      const videos = files.filter(isVideoFile);
      if (videos.length === 0) {
        showToast("No supported video files (.mp4, .mkv, .webm, .m4v, .mov)");
        return;
      }
      if (uploadingRef.current) {
        showToast("Wait for the current upload to finish");
        return;
      }
      uploadingRef.current = true;
      const batch: UploadItem[] = videos.map((f, i) => ({
        id: `${Date.now()}-${i}-${f.name}`,
        name: f.name,
        size: f.size,
        pct: 0,
        status: "queued" as const,
      }));
      // What failed stays until it is dismissed or tried again.
      setUploads((prev) => [
        ...prev.filter(
          (u) => u.status === "error" && !videos.some((f) => f.name === u.name)
        ),
        ...batch,
      ]);

      for (let i = 0; i < videos.length; i++) {
        const file = videos[i];
        const id = batch[i].id;
        setUploads((prev) =>
          prev.map((u) =>
            u.id === id ? { ...u, status: "uploading", pct: 0 } : u
          )
        );
        try {
          await api.uploadImportVideo(file, (pct) => {
            setUploads((prev) =>
              prev.map((u) => (u.id === id ? { ...u, pct } : u))
            );
          });
          setUploads((prev) =>
            prev.map((u) =>
              u.id === id ? { ...u, status: "done", pct: 100 } : u
            )
          );
        } catch (err) {
          const failed = {
            status: "error" as const,
            error: describeError(err, "Upload failed"),
            byProxy: err instanceof ApiError && err.code === PROXY_TOO_LARGE,
          };
          setUploads((prev) =>
            prev.map((u) => (u.id === id ? { ...u, ...failed } : u))
          );
          showError(`Could not upload “${file.name}”`, { key: "upload" });
        }
      }

      uploadingRef.current = false;
      load({ silent: true });
      window.setTimeout(() => {
        setUploads((prev) =>
          prev.every((u) => u.status === "done" || u.status === "error")
            ? prev.filter((u) => u.status === "error")
            : prev
        );
      }, 2500);
    },
    [load, showError, showToast]
  );

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const list = Array.from(e.dataTransfer.files);
    void processFiles(list);
  };

  return (
    <div className="mx-auto max-w-4xl">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="mb-1 text-2xl font-bold text-gray-100">Import</h1>
          <p className="text-sm text-gray-400">
            Drop videos here or into your media folder. Add a title and channel
            to move them into the library.
          </p>
        </div>
        <button
          type="button"
          disabled={scanning}
          aria-busy={scanning || undefined}
          onClick={() => void scanForNewFiles()}
          className={`${button("secondary")} shrink-0`}
          title="Rescan the media folder for videos that are not in the library"
        >
          {scanning ? "Scanning…" : "Scan for new files"}
        </button>
      </div>

      <div
        onDragEnter={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          if (e.currentTarget.contains(e.relatedTarget as Node)) return;
          setDragOver(false);
        }}
        onDrop={onDrop}
        className={`mb-6 rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
          dragOver
            ? "border-accent bg-accent/10"
            : "border-ink-600 bg-ink-900/50"
        }`}
      >
        <p className="text-sm text-gray-300">
          Drop .mp4, .mkv, .webm, .m4v or .mov files here
        </p>
        <p className="mt-1 text-xs text-muted">or</p>
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          className={`${button("secondary")} mt-2`}
        >
          Choose files
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept={VIDEO_ACCEPT}
          multiple
          className="hidden"
          onChange={(e) => {
            const list = Array.from(e.target.files ?? []);
            e.target.value = "";
            void processFiles(list);
          }}
        />
      </div>

      {uploads.length > 0 && (
        <div className="mb-6 space-y-2">
          {uploads.map((u) => (
            <div
              key={u.id}
              data-horde="import-upload"
              className="ui-panel rounded-lg bg-ink-900 px-3 py-2 ring-1 ring-ink-700"
            >
              <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                <span className="min-w-0 truncate text-gray-300">
                  {u.name}
                  {u.size > 0 && (
                    <span className="ml-2 text-muted">
                      {formatSize(u.size)}
                    </span>
                  )}
                </span>
                <span
                  className={
                    u.status === "error"
                      ? "shrink-0 text-danger"
                      : u.status === "done"
                        ? "shrink-0 text-accent"
                        : "shrink-0 text-muted"
                  }
                >
                  {u.status === "error"
                    ? "Not uploaded"
                    : u.status === "done"
                      ? "Done"
                      : u.status === "queued"
                        ? "Queued"
                        : `${u.pct}%`}
                </span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-ink-800">
                <div
                  className={`h-full w-full transition-[transform,background-color] ease-linear ${
                    u.status === "error" ? "bg-danger" : "bg-accent"
                  }`}
                  style={{
                    transform: `translateX(${
                      u.status === "done" || u.status === "error"
                        ? 0
                        : u.pct - 100
                    }%)`,
                  }}
                />
              </div>
              {u.status === "error" && (
                <div className="mt-2 flex items-start justify-between gap-3">
                  <p className="min-w-0 wrap-break-word text-sm text-gray-300">
                    {u.error}
                    {u.byProxy && isAdmin && (
                      <>
                        {" "}
                        <a
                          href={withBase(
                            "/wiki/ops/troubleshooting/#proxy-too-large"
                          )}
                          target="_blank"
                          rel="noreferrer"
                          className="text-accent hover:underline"
                        >
                          How to raise it
                        </a>
                      </>
                    )}
                  </p>
                  <button
                    type="button"
                    onClick={() =>
                      setUploads((prev) => prev.filter((x) => x.id !== u.id))
                    }
                    aria-label={`Dismiss ${u.name}`}
                    title="Dismiss"
                    className="shrink-0 rounded-sm px-1 text-muted hover:text-gray-100"
                  >
                    <CloseIcon />
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <LoadingIndicator />
      ) : items.length === 0 && visibleGroups.length === 0 ? (
        <div className="py-12 text-center text-muted">
          <p className="text-lg">Nothing to import.</p>
          <p className="mt-1 text-sm">
            Drop files above or scan the media folder.
          </p>
        </div>
      ) : (
        <div className="space-y-8">
          {items.length > 0 && (
            <div className="space-y-5">
              {items.length > 1 && readyCount > 0 && can("edit_metadata") && (
                <div
                  className="ui-panel flex flex-wrap items-center justify-between gap-3 rounded-xl bg-ink-900 px-4 py-3 ring-1 ring-ink-700"
                  role="status"
                >
                  <p className="text-sm text-gray-300">
                    {readyCount} of {items.length} files already have a title
                    and channel from their folder, name or sidecar files.
                  </p>
                  <button
                    type="button"
                    disabled={approving}
                    aria-busy={approving || undefined}
                    onClick={() => void approveAllReady()}
                    className={button("primary")}
                  >
                    {approving ? "Approving…" : `Approve ${readyCount} ready`}
                  </button>
                </div>
              )}
              {fetchable.length > 1 && can("edit_metadata") && (
                <div
                  className="ui-panel flex flex-wrap items-center justify-between gap-3 rounded-xl bg-ink-900 px-4 py-3 ring-1 ring-ink-700"
                  role="status"
                >
                  <p className="text-sm text-gray-300">
                    {fetching
                      ? `Looked up ${fetching.done} of ${fetching.total} on YouTube…`
                      : `${fetchable.length} files have a YouTube id but no channel. Horde can look them up on YouTube.`}
                  </p>
                  {fetching ? (
                    <button
                      type="button"
                      disabled={fetching.stopping}
                      onClick={() => {
                        stopFetchRef.current = true;
                        setFetching(
                          (prev) => prev && { ...prev, stopping: true }
                        );
                      }}
                      className={button("secondary")}
                    >
                      {fetching.stopping ? "Stopping…" : "Stop"}
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void fetchAllFromYoutube()}
                      className={button("primary")}
                      title="Look each file up on YouTube and approve it with what YouTube says"
                    >
                      Fetch {fetchable.length} from YouTube
                    </button>
                  )}
                </div>
              )}
              {items.slice(0, shownForms).map((v) => (
                <div key={v.id} data-horde="import-item" className="space-y-2">
                  {(lookups[v.id] ?? v.suggestion) && (
                    <p className="text-xs text-muted">
                      Filled in from{" "}
                      {(lookups[v.id] ?? v.suggestion)?.sources
                        ?.map((src) => SOURCE_LABELS[src] ?? src)
                        .join(", ")}
                      . Check it, then approve.
                    </p>
                  )}
                  <VideoEditForm
                    video={v}
                    prefill={lookups[v.id] ?? v.suggestion}
                    requireChannel
                    saveLabel="Save & approve"
                    onSaved={() => load({ silent: true })}
                  />
                  <div className="flex flex-wrap gap-2">
                    {hasYoutubeSource(v) && can("edit_metadata") && (
                      <button
                        type="button"
                        disabled={lookingUp === v.id}
                        aria-busy={lookingUp === v.id || undefined}
                        onClick={() => void lookUp(v)}
                        className={button("secondary")}
                        title="Fill in the title, channel, date, description and tags from YouTube"
                      >
                        {lookingUp === v.id
                          ? "Looking up…"
                          : "Fetch details from YouTube"}
                      </button>
                    )}
                    <button
                      onClick={async () => {
                        try {
                          await api.skipImport(v.id);
                        } catch (err) {
                          showError(`Could not skip: ${describeError(err)}`);
                        }
                        load({ silent: true });
                      }}
                      className={button("secondary")}
                      title="Remove from the queue without importing. Scan for new files can pick it up again."
                    >
                      Skip
                    </button>
                    {can("delete_videos") && (
                      <button
                        onClick={() => void deleteVideoFile(v)}
                        className={button("danger")}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {items.length > shownForms && (
                <button
                  type="button"
                  onClick={() => setShownForms((n) => n + FORMS_PER_PAGE)}
                  className={`${button("secondary")} w-full`}
                >
                  Show {Math.min(FORMS_PER_PAGE, items.length - shownForms)}{" "}
                  more ({items.length - shownForms} not shown)
                </button>
              )}
            </div>
          )}

          {visibleGroups.length > 0 && (
            <div>
              <button
                onClick={() => setShowDuplicates((v) => !v)}
                className="mb-4 flex items-center gap-2 text-sm font-medium text-gray-300 hover:text-accent"
              >
                <ChevronIcon
                  className={`transition-transform duration-200 ease-fluid ${showDuplicates ? "" : "-rotate-90"}`}
                />
                <span>
                  Possible duplicates ({visibleGroups.length} group
                  {visibleGroups.length === 1 ? "" : "s"})
                </span>
              </button>

              {showDuplicates && (
                <div className="space-y-6">
                  {visibleGroups.map((group) => {
                    const label = verdictLabel(group);
                    const gkey = duplicateGroupKey(group);
                    return (
                      <div
                        key={gkey}
                        className="ui-panel rounded-xl bg-ink-900 p-4 ring-1 ring-ink-700"
                      >
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <p className="text-xs font-medium uppercase tracking-wide text-muted">
                              Duplicate group
                            </p>
                            {label && (
                              <span
                                className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                                  group.ai_error && !group.ai_verdict
                                    ? "bg-warning/15 text-warning"
                                    : group.ai_verdict === "different"
                                      ? "bg-ink-800 text-gray-400"
                                      : group.ai_verdict === "similar"
                                        ? "bg-warning/15 text-warning"
                                        : "bg-accent/15 text-accent"
                                }`}
                              >
                                {label}
                              </span>
                            )}
                            {group.ai_score != null && (
                              <span className="text-[11px] text-muted">
                                score {group.ai_score.toFixed(2)}
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() => dismissGroup(group)}
                            className="text-xs text-muted hover:text-gray-300"
                            title="Hide this group on this browser"
                          >
                            Not a duplicate
                          </button>
                        </div>
                        {(group.ai_reason || group.ai_error) && (
                          <p className="mb-3 text-xs text-gray-400">
                            {group.ai_reason || group.ai_error}
                          </p>
                        )}
                        <div className="space-y-3">
                          {group.videos.map((v) => (
                            <div
                              key={v.id}
                              className="ui-card flex flex-wrap items-center justify-between gap-3 rounded-lg bg-ink-800 px-3 py-2"
                            >
                              <div className="min-w-0 flex-1">
                                <Link
                                  to={`/watch/${v.id}`}
                                  className="truncate text-sm font-medium text-accent hover:underline"
                                >
                                  {v.title}
                                </Link>
                                <p className="text-xs text-muted">
                                  {v.channel} · {v.file_path}
                                </p>
                              </div>
                              <div className="flex shrink-0 gap-2">
                                <button
                                  type="button"
                                  onClick={() => void keepVideo(group, v)}
                                  className="rounded-sm border border-accent/40 px-3 py-1 text-xs text-accent hover:bg-accent/10"
                                  title="Delete the other files in this group"
                                >
                                  Keep this
                                </button>
                                {can("delete_videos") && (
                                  <button
                                    type="button"
                                    onClick={() => void deleteVideoFile(v)}
                                    className={button("danger", "xs")}
                                  >
                                    Delete
                                  </button>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
