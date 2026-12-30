import {
  memo,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useAuth } from "../context/AuthContext";
import { Link } from "react-router-dom";
import {
  api,
  deviceDownloadFileUrl,
  listThumbnailUrl,
  triggerBrowserDownload,
} from "../api";
import { offlineManager } from "../offline/manager";
import { useAskedHere, useOfflineItem } from "../offline/hooks";
import { useDownloads, jobStatus } from "../context/DownloadContext";
import { useToast } from "../context/ToastContext";
import {
  deleteErrorMessage,
  useAfterDelete,
  useTrashRetentionDays,
} from "../queries/trash";
import { deleteConfirmCopy } from "../trash";
import { downloadErrorHint, downloadErrorLabel } from "../downloadErrors";
import type { ChannelStat, DownloadJob, ProgressEvent } from "../types";
import {
  downloadProcessingLabel,
  downloadProgressPercent,
  formatSize,
  youtubeListThumbnailUrl,
} from "../utils";
import {
  PRESET_LABELS,
  PRESET_ORDER,
  finishedQualityLabel,
  jobQualityOptions,
  resolveQualityPreset,
} from "../presets";
import AddToPlaylist from "./AddToPlaylist";
import ChannelPicker from "./ChannelPicker";
import ConfirmDialog from "./ConfirmDialog";
import SubscribePromptTag from "./SubscribePromptTag";
import ThemedSelect from "./ThemedSelect";
import {
  applyActionRowCollapse,
  canChangeJobQuality,
  canEditDownloadJobNotes,
  canManageCompletedLibraryVideo,
  canRedownloadRemovedJob,
  deviceJobLabel,
  heldReasonFor,
  isLibraryVideoGone,
  showsWorkingSheen,
  untitledDownloadName,
} from "./downloadJobCardState";

import { getItem, setItem } from "../storage";
import DownloadBar from "./DownloadBar";
import { ArrowIcon, CheckIcon, CloseIcon, ToTopIcon } from "./icons";
import RollingNumber from "./RollingNumber";
import { percentText } from "./rollingNumber";
import { withBase } from "../basePath";
interface Props {
  job: DownloadJob;
  live?: ProgressEvent;
  channels: ChannelStat[];
  active?: boolean;
  /** Waiting behind others: offer to put it first. */
  canGoNext?: boolean;
}

const labelClass = "mb-1 block text-xs font-medium text-gray-400";
const SKIP_DISMISS_CONFIRM_KEY = "horde.downloads.skip-dismiss-confirm";

function stripAnsi(text: string): string {
  // eslint-disable-next-line no-control-regex -- matching the ESC byte is the point of stripping ANSI codes
  return text.replace(/\x1b\[[0-9;]*m/g, "");
}

function skipDismissConfirm(): boolean {
  return getItem(SKIP_DISMISS_CONFIRM_KEY) === "1";
}

// Memoized: unrelated SSE progress ticks re-render other cards' props by reference only.
function DownloadJobCard({
  job,
  live,
  channels,
  active = false,
  canGoNext = false,
}: Props) {
  const { can, user } = useAuth();
  const {
    updateJobOverrides,
    retryJob,
    cancelJob,
    moveJob,
    dismissJob,
    submitDownload,
    changeJobQuality,
    refreshJobs,
  } = useDownloads();
  const { showError } = useToast();
  const afterDelete = useAfterDelete();
  const deleteCopy = deleteConfirmCopy(useTrashRetentionDays(), { count: 1 });
  const status = jobStatus(job, live);
  const maxBytesRef = useRef(0);
  if (status === "downloading" || status === "processing") {
    if (live?.downloaded_bytes) {
      maxBytesRef.current = Math.max(
        maxBytesRef.current,
        live.downloaded_bytes
      );
    }
  } else {
    maxBytesRef.current = 0;
  }
  const downloaded = Math.max(maxBytesRef.current, live?.downloaded_bytes ?? 0);
  const liveTotal = status === "downloading" ? live?.total_bytes : undefined;
  const percent = downloadProgressPercent(
    live?.progress ?? job.progress,
    status === "downloading" ? downloaded : undefined,
    liveTotal
  );
  const sheen = showsWorkingSheen(status);
  const completed = status === "completed";
  const failed = status === "error";
  const cancelled = status === "cancelled";
  const ended = completed || failed || cancelled;
  const canChangeQuality = canChangeJobQuality(
    status,
    failed,
    cancelled,
    completed
  );
  const videoId = live?.video_id ?? job.video_id;
  const isDeviceJob = (live?.destination ?? job.destination) === "device";
  const { item: offlineItem, progress: offlineProgress } = useOfflineItem(
    isDeviceJob ? -job.id : null
  );
  const askedHere = useAskedHere(job.id, user?.id);
  const deviceLabel = deviceJobLabel({
    here: offlineItem !== undefined || askedHere,
    mine: job.mine,
    requestedBy: job.requested_by,
  });
  const videoGone = isLibraryVideoGone(
    isDeviceJob,
    job.video_missing,
    job.superseded
  );
  const canEditNotes = canEditDownloadJobNotes(
    isDeviceJob,
    failed,
    cancelled,
    videoGone,
    completed
  );
  const inLibrary = canManageCompletedLibraryVideo(
    completed,
    isDeviceJob,
    videoGone,
    videoId
  );
  const canRedownload = canRedownloadRemovedJob(
    completed,
    isDeviceJob,
    failed,
    job.video_missing,
    job.superseded
  );
  const isReplacing =
    active &&
    Boolean(job.replace_video_id) &&
    !completed &&
    !failed &&
    !cancelled;

  const resolveTitle = () =>
    job.title_override ?? live?.title ?? job.title ?? "";
  const resolveChannel = () =>
    job.channel_override ?? live?.channel ?? job.channel ?? "";

  const [title, setTitle] = useState(resolveTitle);
  const [channel, setChannel] = useState(resolveChannel);
  // Set when every thumbnail URL failed, so "No preview" replaces a broken image.
  const [thumbFailedFor, setThumbFailedFor] = useState<string | null>(null);
  const [note, setNote] = useState(job.notes_pending ?? "");
  const [saved, setSaved] = useState(false);
  const [showNote, setShowNote] = useState(Boolean(job.notes_pending));
  const noteInputId = useId();
  const [dismissConfirm, setDismissConfirm] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [cancelConfirm, setCancelConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [playlistOpen, setPlaylistOpen] = useState(false);
  const [dontAskAgain, setDontAskAgain] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [redownloading, setRedownloading] = useState(false);
  const [changingQuality, setChangingQuality] = useState(false);
  const [sourcePresets, setSourcePresets] = useState<string[]>(
    () => job.available_presets ?? []
  );
  const [editingTitle, setEditingTitle] = useState(false);
  const retryingRef = useRef(false);
  const redownloadingRef = useRef(false);
  const editingTitleRef = useRef(false);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const actionRowRef = useRef<HTMLDivElement | null>(null);
  const collapseRoRef = useRef<ResizeObserver | null>(null);
  editingTitleRef.current = editingTitle;

  const savedTitle = useRef(resolveTitle());
  const savedChannel = useRef(resolveChannel());

  useEffect(() => {
    const t = resolveTitle();
    const c = resolveChannel();
    const n = job.notes_pending ?? "";
    if (!editingTitleRef.current) {
      setTitle(t);
      savedTitle.current = t;
    }
    setChannel(c);
    setNote(n);
    savedChannel.current = c;
  }, [job, live?.title, live?.channel]); // eslint-disable-line react-hooks/exhaustive-deps -- resolveTitle/resolveChannel are derived from exactly these inputs

  useEffect(() => {
    if (!editingTitle) return;
    const el = titleInputRef.current;
    if (!el) return;
    el.focus();
    el.select();
  }, [editingTitle]);

  const storedPresets = job.available_presets;
  useEffect(() => {
    if (storedPresets && storedPresets.length > 0) {
      setSourcePresets(storedPresets);
    }
  }, [job.id, storedPresets]);

  const qualityOptions = jobQualityOptions(sourcePresets, job.quality_preset, [
    ...PRESET_ORDER,
  ]);
  const displayPreset = resolveQualityPreset(
    job.quality_preset || "best",
    sourcePresets
  );
  const finishedRes = completed
    ? finishedQualityLabel(job.quality_preset, job.height_px, sourcePresets)
    : "";
  const inFlightRes =
    !completed && job.quality_preset
      ? (PRESET_LABELS[displayPreset] ?? displayPreset)
      : "";
  const resLabel = completed ? finishedRes : inFlightRes;

  const setActionRow = useCallback((node: HTMLDivElement | null) => {
    collapseRoRef.current?.disconnect();
    collapseRoRef.current = null;
    actionRowRef.current = node;
    if (!node) return;
    applyActionRowCollapse(node);
    const ro = new ResizeObserver(() => applyActionRowCollapse(node));
    ro.observe(node);
    collapseRoRef.current = ro;
  }, []);

  useLayoutEffect(() => {
    const row = actionRowRef.current;
    if (row) applyActionRowCollapse(row);
  });

  const isDirty =
    title !== savedTitle.current || channel !== savedChannel.current;

  const flashSaved = () => {
    setSaved(true);
    window.setTimeout(() => setSaved(false), 1500);
  };

  const canEditTitle = !cancelled && !videoGone;

  const startTitleEdit = () => {
    if (!canEditTitle) return;
    setEditingTitle(true);
  };

  const save = async () => {
    if (videoGone) return;
    try {
      if (completed && videoId) {
        await api.updateVideo(videoId, {
          title: title.trim() || undefined,
          channel: channel.trim() || undefined,
          notes: note.trim() || undefined,
        });
      } else if (!completed && !failed && !cancelled) {
        await updateJobOverrides(job.id, { title, channel, notes: note });
      }
      savedTitle.current = title;
      savedChannel.current = channel;
      flashSaved();
    } catch {
      // leave fields as-is on failure
    }
  };

  const finishTitleEdit = async (commit: boolean) => {
    editingTitleRef.current = false;
    if (!commit) {
      setTitle(savedTitle.current);
      setEditingTitle(false);
      return;
    }
    setEditingTitle(false);
    if (title !== savedTitle.current) {
      await save();
    }
  };

  const saveNote = async () => {
    if (!canEditNotes) return;
    try {
      if (completed && videoId) {
        await api.updateVideo(videoId, { notes: note.trim() || null });
      } else {
        await updateJobOverrides(job.id, { notes: note });
      }
      flashSaved();
    } catch {
      // ignore
    }
  };

  const confirmDismiss = async () => {
    if (dontAskAgain) {
      setItem(SKIP_DISMISS_CONFIRM_KEY, "1");
    }
    setDismissConfirm(false);
    await dismissJob(job.id);
  };

  const onDismiss = async () => {
    if (ended) {
      if (skipDismissConfirm()) {
        await dismissJob(job.id);
        return;
      }
      setDontAskAgain(false);
      setDismissConfirm(true);
      return;
    }
    setCancelConfirm(true);
  };

  const confirmCancel = async () => {
    setCancelConfirm(false);
    await cancelJob(job.id);
  };

  const confirmDeleteFromLibrary = async () => {
    if (!videoId || deleting) return;
    setDeleting(true);
    try {
      const { trashEntryIds } = await api.deleteVideo(videoId, true);
      setDeleteConfirm(false);
      refreshJobs();
      afterDelete(
        trashEntryIds,
        trashEntryIds.length ? "Moved to the trash" : "Deleted from library"
      );
    } catch (err) {
      showError(deleteErrorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  const onRetry = async () => {
    if (retryingRef.current) return;
    retryingRef.current = true;
    setRetrying(true);
    try {
      await retryJob(job.id, {
        title,
        channel,
        destination: isDeviceJob ? "device" : "library",
      });
    } catch {
      retryingRef.current = false;
      setRetrying(false);
    }
  };

  const onRedownload = async () => {
    if (redownloadingRef.current || !job.url) return;
    redownloadingRef.current = true;
    setRedownloading(true);
    try {
      await submitDownload(job.url, job.quality_preset || "best", {
        title: title.trim() || undefined,
        channel: channel.trim() || undefined,
        notes: note.trim() || undefined,
        destination: "library",
      });
    } finally {
      redownloadingRef.current = false;
      setRedownloading(false);
    }
  };

  const onChangeQuality = async (preset: string) => {
    if (!canChangeQuality || changingQuality) return;
    if (preset === displayPreset) return;
    setChangingQuality(true);
    try {
      await changeJobQuality(job.id, preset);
    } catch {
      // job refresh in context restores the previous preset
    } finally {
      setChangingQuality(false);
    }
  };

  const heldReason = heldReasonFor(
    status,
    job.paused,
    live?.held_reason,
    job.held_reason
  );
  const statusLabel = failed ? (
    downloadErrorLabel(live?.error_kind ?? job.error_kind)
  ) : cancelled ? (
    "Cancelled"
  ) : completed ? (
    "Done"
  ) : status === "processing" ? (
    downloadProcessingLabel(live?.stage)
  ) : status === "queued" ? (
    heldReason ? (
      "Waiting"
    ) : job.paused || live?.status === "queued" ? (
      "Paused"
    ) : (
      "Queued"
    )
  ) : (
    <RollingNumber value={percent} format={percentText} />
  );

  const remoteList = youtubeListThumbnailUrl(job.url, job.thumbnail_url);
  const thumbFallbacks = [
    completed && videoId ? listThumbnailUrl(videoId) : null,
    remoteList,
    completed && videoId ? withBase(`/api/thumbnails/${videoId}`) : null,
    job.thumbnail_url,
  ].filter((u, i, arr): u is string => !!u && arr.indexOf(u) === i);
  const thumbSrc = thumbFallbacks[0] ?? null;

  const errorKind = failed
    ? (live?.error_kind ?? job.error_kind ?? null)
    : null;
  const errorMsg =
    failed && !completed ? stripAnsi(live?.error ?? job.error ?? "") : "";
  const errorHint = failed ? downloadErrorHint(errorKind) : null;

  const sizeLabel = (() => {
    if (completed) {
      const bytes = live?.file_size ?? job.file_size;
      return bytes ? formatSize(bytes) : "";
    }
    if (status === "downloading") {
      const total = liveTotal;
      if (total) {
        return `${formatSize(downloaded || null)} / ${formatSize(total)}`;
      }
      if (downloaded) return formatSize(downloaded);
    }
    return "";
  })();

  return (
    <>
      <div
        className={`ui-panel relative rounded-xl border border-ink-700 bg-ink-900 p-5 ring-1 ring-ink-700${
          videoGone ? " opacity-60" : ""
        }${playlistOpen ? " z-30" : ""}`}
      >
        {active && (
          // Accent bar on the card's outline: 4px down the left edge, fading
          // out a few pixels into the rounded corners.
          <span
            aria-hidden
            className="pointer-events-none absolute -inset-px rounded-[inherit] border-y border-l-4 border-accent [mask-image:linear-gradient(to_right,#000_5px,transparent_11px)]"
          />
        )}
        <div className="mb-3 flex items-start justify-between gap-3 text-sm">
          <span className="flex min-w-0 flex-1 items-center gap-2 font-medium text-gray-200">
            {canGoNext && (
              <button
                type="button"
                onClick={(e) => {
                  // This button goes away: keep the focus on the card.
                  e.currentTarget
                    .closest<HTMLElement>("[role=group]")
                    ?.focus({ preventScroll: true });
                  void moveJob(job.id, null);
                }}
                title="Download next"
                aria-label="Download next"
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-ink-600 bg-ink-800 text-base leading-none text-gray-300 hover:border-accent/60 hover:text-accent"
              >
                <ToTopIcon />
              </button>
            )}
            {completed && !videoGone && <CheckIcon className="text-accent" />}
            {failed && <CloseIcon className="text-danger" />}
            {editingTitle ? (
              <input
                ref={titleInputRef}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                onBlur={() => {
                  if (!editingTitleRef.current) return;
                  void finishTitleEdit(true);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void finishTitleEdit(true);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    void finishTitleEdit(false);
                  }
                }}
                placeholder="Title"
                className="min-w-0 flex-1 rounded-md border border-ink-600 bg-ink-950 px-2 py-1 text-sm font-medium text-gray-100 outline-hidden focus:border-accent"
              />
            ) : (
              <>
                <span
                  className={`min-w-0 truncate${
                    videoGone ? " text-muted line-through" : ""
                  }${canEditTitle ? " cursor-text" : ""}`}
                  // Pointer shortcut; keyboard users use the "Edit title" button.
                  role="presentation"
                  onClick={startTitleEdit}
                  title={title || job.url || undefined}
                >
                  {title ||
                    untitledDownloadName(
                      completed || failed || cancelled,
                      job.url
                    )}
                </span>
                {canEditTitle && (
                  <button
                    type="button"
                    onClick={startTitleEdit}
                    className="flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-muted hover:text-accent"
                    title="Edit title"
                    aria-label="Edit title"
                  >
                    <svg
                      viewBox="0 0 24 24"
                      className="h-3.5 w-3.5"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden
                    >
                      <path d="M12 20h9" />
                      <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
                    </svg>
                  </button>
                )}
              </>
            )}
            {job.superseded && (
              <span className="shrink-0 rounded-sm bg-ink-800 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-muted">
                Replaced
              </span>
            )}
            {job.video_missing && !job.superseded && (
              <span className="shrink-0 rounded-sm bg-ink-800 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-muted">
                Removed
              </span>
            )}
            {isReplacing && (
              <span className="shrink-0 rounded-sm bg-accent/15 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-accent">
                Replacing
              </span>
            )}
            {isDeviceJob && (
              <span
                className="max-w-36 shrink-0 truncate rounded-sm bg-accent/15 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-accent"
                title={deviceLabel}
              >
                {deviceLabel}
              </span>
            )}
          </span>
          <div className="flex shrink-0 items-center gap-2">
            {!completed && (
              <span className={`${failed ? "text-danger" : "text-gray-400"}`}>
                {statusLabel}
              </span>
            )}
            {/* Finished, it goes off everybody's list: not somebody else's. */}
            {(!ended || job.may_remove !== false) && (
              <button
                type="button"
                onClick={onDismiss}
                className={
                  ended
                    ? "flex h-7 w-7 items-center justify-center rounded-md border border-ink-600 bg-ink-800 text-base leading-none text-gray-400 hover:bg-ink-700 hover:text-gray-200"
                    : "flex h-7 w-7 items-center justify-center rounded-md border border-ink-600 bg-ink-800 text-base leading-none text-gray-300 hover:border-danger/60 hover:bg-danger/10 hover:text-danger"
                }
                title={
                  ended
                    ? completed
                      ? "Remove from list (video stays in library)"
                      : "Remove from list"
                    : "Cancel download"
                }
                aria-label={ended ? "Remove from list" : "Cancel download"}
              >
                <CloseIcon />
              </button>
            )}
          </div>
        </div>

        <div className="flex items-start gap-4">
          <div
            className={`hidden h-27 w-52 shrink-0 overflow-hidden rounded-lg bg-ink-800 sm:block${
              videoGone ? " grayscale" : ""
            }`}
          >
            {thumbSrc && thumbFailedFor !== thumbSrc ? (
              <img
                loading="lazy"
                width={96}
                height={56}
                key={`${job.id}-${thumbSrc}`}
                src={thumbSrc}
                alt=""
                decoding="async"
                className="h-full w-full object-cover"
                onError={(e) => {
                  const el = e.currentTarget;
                  const nextIdx = Number(el.dataset.fallbackIdx || "0") + 1;
                  const next = thumbFallbacks[nextIdx];
                  if (!next) {
                    setThumbFailedFor(thumbSrc);
                    return;
                  }
                  el.dataset.fallbackIdx = String(nextIdx);
                  el.src = next;
                }}
              />
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-muted">
                No preview
              </div>
            )}
          </div>

          <div className="min-w-0 flex-1">
            {!completed && !failed && !cancelled && (
              <DownloadBar percent={percent} working={sheen} className="mb-4" />
            )}

            {heldReason && (
              <p className="mb-3 text-xs text-warning">{heldReason}</p>
            )}

            {failed && (errorMsg || errorHint) && (
              <div className="mb-3 space-y-1 text-sm text-danger">
                {errorMsg && <p className="wrap-anywhere">{errorMsg}</p>}
                {errorHint && errorHint !== errorMsg && (
                  <p className="text-xs text-danger">{errorHint}</p>
                )}
              </div>
            )}

            {!cancelled && (
              <div className="w-full sm:max-w-md">
                <span className={labelClass}>Channel</span>
                <ChannelPicker
                  value={channel}
                  onChange={setChannel}
                  channels={channels}
                  placeholder="Channel"
                />
              </div>
            )}

            {canEditNotes && (showNote || note) && (
              <div className="mt-3">
                <div className="mb-1 flex items-baseline justify-between gap-2">
                  <label htmlFor={noteInputId} className={labelClass + " mb-0"}>
                    Note
                  </label>
                </div>
                <textarea
                  id={noteInputId}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  rows={2}
                  placeholder="Personal note about this video…"
                  className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent"
                />
              </div>
            )}

            <div
              ref={setActionRow}
              className="mt-3 flex min-w-0 flex-nowrap items-center gap-1.5 overflow-x-hidden sm:gap-2"
            >
              {completed &&
                isDeviceJob &&
                offlineItem?.status === "complete" && (
                  <Link
                    to={`/watch/${-job.id}`}
                    className="inline-block shrink-0 whitespace-nowrap rounded-lg bg-accent/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-accent hover:bg-accent/25"
                  >
                    Watch
                  </Link>
                )}
              {completed &&
                isDeviceJob &&
                (offlineItem?.status === "queued" ||
                  offlineItem?.status === "downloading") && (
                  <span className="shrink-0 whitespace-nowrap text-xs text-gray-400 sm:text-sm">
                    Saving offline{" "}
                    <RollingNumber
                      value={Math.round(offlineProgress * 100)}
                      format={percentText}
                    />
                  </span>
                )}
              {completed && isDeviceJob && offlineItem?.status === "error" && (
                <button
                  type="button"
                  onClick={() => void offlineManager.downloadJob(job)}
                  className="inline-block shrink-0 whitespace-nowrap rounded-lg bg-danger/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-danger hover:bg-danger/25"
                >
                  Retry
                </button>
              )}
              {completed && isDeviceJob && (
                <button
                  type="button"
                  onClick={() =>
                    triggerBrowserDownload(deviceDownloadFileUrl(job.id))
                  }
                  className="inline-block shrink-0 whitespace-nowrap rounded-lg bg-accent/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-accent hover:bg-accent/25"
                >
                  Save file
                </button>
              )}
              {inLibrary && videoId != null && (
                <>
                  <Link
                    to={`/watch/${videoId}`}
                    className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg bg-accent/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-accent hover:bg-accent/25"
                  >
                    Watch <ArrowIcon className="rotate-180" />
                  </Link>
                  {can("delete_videos") && (
                    <button
                      type="button"
                      onClick={() => setDeleteConfirm(true)}
                      disabled={deleting}
                      title="Delete this video from your library"
                      className="shrink-0 whitespace-nowrap rounded-lg bg-danger/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-danger hover:bg-danger/25 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      Delete
                    </button>
                  )}
                  <div data-collapse="playlist" className="shrink-0">
                    <AddToPlaylist
                      videoId={videoId}
                      buttonClassName="shrink-0 whitespace-nowrap rounded-lg bg-ink-800 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm text-gray-200 hover:bg-ink-700"
                      onOpenChange={setPlaylistOpen}
                    />
                  </div>
                </>
              )}
              {canRedownload && (
                <button
                  type="button"
                  onClick={onRedownload}
                  disabled={redownloading || !job.url}
                  className="shrink-0 whitespace-nowrap rounded-lg bg-accent/15 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm font-medium text-accent hover:bg-accent/25 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {redownloading ? "Starting…" : "Redownload"}
                </button>
              )}
              {completed && !isDeviceJob && videoGone && (
                <span className="shrink-0 whitespace-nowrap text-xs text-muted">
                  {job.video_missing
                    ? "Video no longer in library"
                    : "Superseded by a newer download"}
                </span>
              )}
              {(failed || cancelled) && (
                <button
                  type="button"
                  onClick={onRetry}
                  disabled={retrying}
                  className="shrink-0 whitespace-nowrap rounded-lg bg-ink-800 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm text-gray-200 hover:bg-ink-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {retrying ? "Retrying…" : "Retry"}
                </button>
              )}
              {!failed && !cancelled && !videoGone && isDirty && (
                <button
                  onClick={save}
                  className="shrink-0 whitespace-nowrap rounded-lg bg-ink-800 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm text-gray-200 hover:bg-ink-700"
                >
                  Save changes
                </button>
              )}
              {canEditNotes && (
                <button
                  onClick={() => setShowNote((v) => !v)}
                  className="shrink-0 whitespace-nowrap rounded-lg bg-ink-800 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm text-gray-200 hover:bg-ink-700"
                >
                  {showNote ? "Hide note" : "Add note"}
                </button>
              )}
              {canEditNotes && showNote && (
                <button
                  onClick={saveNote}
                  className="shrink-0 whitespace-nowrap rounded-lg bg-ink-800 px-2 py-1 text-xs sm:px-2.5 sm:py-1.5 sm:text-sm text-gray-200 hover:bg-ink-700"
                >
                  Save note
                </button>
              )}
              {saved && (
                <span className="shrink-0 text-xs text-accent">Saved</span>
              )}
              <span
                className="min-w-0 flex-1"
                data-collapse-ignore
                aria-hidden
              />
              {sizeLabel ? (
                <span
                  data-collapse="size"
                  className="shrink-0 whitespace-nowrap text-xs text-muted"
                >
                  {sizeLabel}
                </span>
              ) : null}
              {canChangeQuality ? (
                <div
                  data-collapse="res"
                  className="shrink-0"
                  role="presentation"
                  onClick={(e) => e.stopPropagation()}
                >
                  <ThemedSelect
                    aria-label="Download resolution"
                    size="compact"
                    align="right"
                    value={displayPreset}
                    disabled={changingQuality}
                    options={qualityOptions.map((p) => ({
                      value: p,
                      label: PRESET_LABELS[p] ?? p,
                    }))}
                    onChange={(preset) => void onChangeQuality(preset)}
                  />
                </div>
              ) : resLabel ? (
                <span
                  data-collapse="res"
                  className="shrink-0 whitespace-nowrap rounded-sm bg-ink-800 px-1.5 py-0.5 text-xs text-gray-400"
                >
                  {resLabel}
                </span>
              ) : null}
              {completed && (!videoGone || isDeviceJob) && (
                <span
                  data-collapse="done"
                  className="shrink-0 whitespace-nowrap text-xs text-gray-400"
                >
                  Done
                </span>
              )}
            </div>
            {job.subscribe_prompt && completed && !videoGone && (
              <SubscribePromptTag
                prompt={job.subscribe_prompt}
                onAnswered={refreshJobs}
              />
            )}
          </div>
        </div>
      </div>
      {dismissConfirm ? (
        <ConfirmDialog
          title="Remove this card?"
          body={
            !completed
              ? "Nothing was saved, so no video is lost."
              : isDeviceJob
                ? "The temporary file on the server will be deleted."
                : "The video stays in your library. To delete the file, use Delete."
          }
          confirmLabel="Remove"
          onCancel={() => setDismissConfirm(false)}
          onConfirm={() => void confirmDismiss()}
        >
          <label className="mt-4 flex cursor-pointer items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              checked={dontAskAgain}
              onChange={(e) => setDontAskAgain(e.target.checked)}
              className="rounded-sm border-ink-600"
            />
            Don’t ask again
          </label>
        </ConfirmDialog>
      ) : null}
      {deleteConfirm ? (
        <ConfirmDialog
          title={deleteCopy.title}
          body={`${deleteCopy.body} This card stays so you can redownload. Use × if you only want to hide the card.`}
          confirmLabel={deleteCopy.confirmLabel}
          danger
          busy={deleting}
          busyLabel={deleteCopy.busyLabel}
          onCancel={() => {
            if (!deleting) setDeleteConfirm(false);
          }}
          onConfirm={() => void confirmDeleteFromLibrary()}
        />
      ) : null}
      {cancelConfirm ? (
        <ConfirmDialog
          title="Cancel this download?"
          body="The download will stop. You can retry it later from this page."
          confirmLabel="Cancel download"
          cancelLabel="Keep downloading"
          danger
          onCancel={() => setCancelConfirm(false)}
          onConfirm={() => void confirmCancel()}
        />
      ) : null}
    </>
  );
}

export default memo(DownloadJobCard);
