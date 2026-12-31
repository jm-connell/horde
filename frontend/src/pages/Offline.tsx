import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  deviceDownloadFileUrl,
  downloadFileUrl,
  listThumbnailUrl,
  triggerBrowserDownload,
} from "../api";
import DownloadBar from "../components/DownloadBar";
import { SaveFileIcon } from "../components/downloadIcons";
import {
  CloseIcon,
  PauseIcon,
  PlayIcon,
  RefreshIcon,
} from "../components/icons";
import PrivateDownloadsNotice from "../components/PrivateDownloadsNotice";
import { useAuth } from "../context/AuthContext";
import { useConfirm } from "../context/ConfirmContext";
import { useDownloads } from "../context/DownloadContext";
import { deviceAccounts, type AccountRegistry } from "../offline/accounts";
import { connectivity } from "../offline/connectivity";
import type { OfflineItem } from "../offline/db";
import {
  itemProgress,
  useConnectivity,
  useDeviceAccounts,
  useOfflineDownloads,
  useOfflineResumePositions,
} from "../offline/hooks";
import { offlineManager } from "../offline/manager";
import HttpsHelp from "../components/HttpsHelp";
import { formatDuration, formatSize } from "../utils";
import { button } from "../components/buttons";
import { withBase } from "../basePath";

/** Both sizes are saved with a library video; a device download has only one. */
function thumbUrl(item: OfflineItem, small: boolean): string {
  return small && item.videoId > 0
    ? listThumbnailUrl(item.videoId)
    : withBase(`/api/thumbnails/${item.videoId}`);
}

function Thumb({
  item,
  className,
  small = false,
}: {
  item: OfflineItem;
  className: string;
  /** The ~320px picture, for a list row; stretched over a card it is blurry. */
  small?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <div className={`relative overflow-hidden bg-ink-800 ${className}`}>
      {failed ? null : (
        <img
          decoding="async"
          src={thumbUrl(item, small)}
          alt=""
          loading="lazy"
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      )}
    </div>
  );
}

/** "Saved by jon" for a download another account saved; null for your own. */
function savedBy(
  item: OfflineItem,
  viewer: number | undefined,
  accounts: AccountRegistry
): string | null {
  if (item.owner === undefined || item.owner === viewer) return null;
  return `Saved by ${accounts.get(item.owner)?.username ?? item.ownerName ?? "another account"}`;
}

function useRemove(viewer: number | undefined, accounts: AccountRegistry) {
  const confirm = useConfirm();
  return async (item: OfflineItem) => {
    const other = savedBy(item, viewer, accounts);
    const ok = await confirm({
      title: "Remove offline download?",
      body: `"${item.video.title}" will be removed from this device${other ? `, for everybody. ${other}.` : "."}`,
      confirmLabel: "Remove",
      danger: true,
    });
    if (ok) await offlineManager.remove(item.videoId);
  };
}

const btn = button("secondary", "sm");
const iconBtn = "flex h-9 w-9 items-center justify-center rounded-lg border";
const quietIconBtn = `${iconBtn} border-ink-600 bg-ink-800 text-gray-300 hover:bg-ink-700 hover:text-gray-100`;

const ACTIVE_ORDER: OfflineItem["status"][] = [
  "downloading",
  "error",
  "queued",
  "paused",
];

/** With more videos than this under way, those behind the first share a box. */
const FULL_ROWS = 4;

function rowStatus(item: OfflineItem): string {
  switch (item.status) {
    case "queued":
      return "Waiting";
    case "paused":
      return "Paused";
    case "error":
      return `Error: ${item.error || "download failed"}`;
    default:
      return "Downloading";
  }
}

function RowButtons({
  item,
  onRemove,
}: {
  item: OfflineItem;
  onRemove: (item: OfflineItem) => void;
}) {
  const { title } = item.video;
  return (
    <div className="flex shrink-0 gap-2">
      {item.status === "downloading" || item.status === "queued" ? (
        <button
          type="button"
          aria-label={`Pause ${title}`}
          title="Pause"
          className={quietIconBtn}
          onClick={() => offlineManager.pause(item.videoId)}
        >
          <PauseIcon />
        </button>
      ) : null}
      {item.status === "paused" ? (
        <button
          type="button"
          aria-label={`Resume ${title}`}
          title="Resume"
          className={quietIconBtn}
          onClick={() => offlineManager.resume(item.videoId)}
        >
          <PlayIcon />
        </button>
      ) : null}
      {item.status === "error" ? (
        <button
          type="button"
          aria-label={`Retry ${title}`}
          title="Retry"
          className={quietIconBtn}
          // A device download has no library video to start over from.
          onClick={() =>
            item.videoId < 0
              ? offlineManager.resume(item.videoId)
              : void offlineManager.download(item.video)
          }
        >
          <RefreshIcon />
        </button>
      ) : null}
      <button
        type="button"
        aria-label={`Remove ${title} from this device`}
        title="Remove download"
        className={`${iconBtn} border-danger/40 text-danger hover:border-danger hover:bg-danger/10`}
        onClick={() => onRemove(item)}
      >
        <CloseIcon />
      </button>
    </div>
  );
}

/** One line of a long list: 30 videos saved for a trip stay one box high. */
function WaitingRow({
  item,
  onRemove,
}: {
  item: OfflineItem;
  onRemove: (item: OfflineItem) => void;
}) {
  return (
    <li
      data-horde="offline-waiting"
      className="flex items-center gap-3 rounded-lg p-1.5"
    >
      <Thumb item={item} small className="h-10 w-18 shrink-0 rounded-sm" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-gray-200">{item.video.title}</p>
        <p
          className={`truncate text-xs ${item.status === "error" ? "text-danger" : "text-muted"}`}
        >
          {rowStatus(item)}
        </p>
      </div>
      <RowButtons item={item} onRemove={onRemove} />
    </li>
  );
}

function DownloadingRow({
  item,
  liveBytes,
  savedByLabel,
  onRemove,
}: {
  item: OfflineItem;
  liveBytes: ReadonlyMap<number, number>;
  savedByLabel: string | null;
  onRemove: (item: OfflineItem) => void;
}) {
  const { title } = item.video;
  const { progress, bytes } = itemProgress(item, liveBytes);
  const pct = Math.round(Math.min(1, progress) * 100);
  return (
    <li
      data-horde="offline-downloading"
      className="ui-panel rounded-lg border border-ink-700 bg-ink-900 p-3"
    >
      <div className="flex items-start gap-3">
        <Thumb
          item={item}
          small
          className="h-14 w-24 shrink-0 rounded-lg sm:h-16 sm:w-28"
        />
        <div className="min-w-0 flex-1">
          <p className="line-clamp-2 text-sm font-medium text-gray-100">
            {title}
          </p>
          {item.video.channel ? (
            <p className="truncate text-xs text-muted">{item.video.channel}</p>
          ) : null}
          {savedByLabel ? (
            <p className="truncate text-xs text-muted">{savedByLabel}</p>
          ) : null}
        </div>
        <RowButtons item={item} onRemove={onRemove} />
      </div>
      <DownloadBar
        percent={pct}
        working={item.status === "downloading"}
        className="mt-3"
      />
      <p
        className={`mt-1.5 text-xs tabular-nums ${item.status === "error" ? "text-danger" : "text-gray-400"}`}
      >
        {rowStatus(item)}
        {item.totalBytes
          ? ` · ${formatSize(bytes) || "0 B"} / ${formatSize(item.totalBytes)}`
          : ""}
      </p>
    </li>
  );
}

function DownloadedCard({
  item,
  positionSec,
  savedByLabel,
  fileUrl,
  onRemove,
}: {
  item: OfflineItem;
  /** The signed-in account's place in it, on this device. */
  positionSec: number;
  savedByLabel: string | null;
  /** Where the server has it as a plain file; null when it cannot be had. */
  fileUrl: string | null;
  onRemove: (item: OfflineItem) => void;
}) {
  const v = item.video;
  const dur = v.duration_sec;
  const resume =
    positionSec > 0 && dur ? Math.min(100, (positionSec / dur) * 100) : 0;
  return (
    <li className="group relative">
      <Link to={`/watch/${item.videoId}`} className="block">
        <div className="relative">
          <Thumb item={item} className="aspect-video w-full rounded-lg" />
          {dur ? (
            <span className="absolute bottom-1.5 right-1.5 rounded-sm bg-black/80 px-1.5 py-0.5 text-xs text-white">
              {formatDuration(dur)}
            </span>
          ) : null}
          {resume > 0 ? (
            <div className="absolute inset-x-0 bottom-0 h-1 bg-black/50">
              <div
                className="h-full bg-accent"
                style={{ width: `${resume}%` }}
              />
            </div>
          ) : null}
        </div>
        <p className="mt-2 line-clamp-2 pr-7 text-sm font-medium text-gray-100">
          {v.title}
        </p>
        {/* The size sits beside the Remove button, to pick what to clear out. */}
        <div
          className={`flex items-end gap-2 text-xs text-muted ${fileUrl ? "pr-15" : "pr-8"}`}
        >
          <div className="min-w-0 flex-1">
            {v.channel ? <p className="truncate">{v.channel}</p> : null}
            {savedByLabel ? <p className="truncate">{savedByLabel}</p> : null}
          </div>
          <span className="shrink-0 tabular-nums">
            {formatSize(item.totalBytes)}
          </span>
        </div>
      </Link>
      {fileUrl && (
        <button
          type="button"
          aria-label={`Save ${v.title} as a video file`}
          title="Save as a video file"
          onClick={() => triggerBrowserDownload(fileUrl)}
          className="absolute right-7 -bottom-1.5 rounded-lg p-1.5 text-muted hover:text-accent"
        >
          <SaveFileIcon />
        </button>
      )}
      <button
        type="button"
        aria-label={`Remove ${v.title} from this device`}
        title="Remove download"
        onClick={() => onRemove(item)}
        className="absolute -bottom-1.5 right-0 rounded-lg p-1.5 text-muted hover:bg-danger/10 hover:text-danger"
      >
        <svg
          viewBox="0 0 24 24"
          className="h-4 w-4"
          fill="none"
          stroke="currentColor"
          strokeWidth={2}
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden
        >
          <path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 10v6M14 10v6" />
        </svg>
      </button>
    </li>
  );
}

export default function OfflinePage({
  embedded = false,
}: {
  embedded?: boolean;
}) {
  const snap = useOfflineDownloads();
  const positions = useOfflineResumePositions();
  const conn = useConnectivity();
  const accounts = useDeviceAccounts();
  const { user, refresh } = useAuth();
  const viewer = user?.id;
  // A copy plays without asking the server, so ask here what the account may
  // watch by now (parental controls).
  useEffect(() => void refresh(), [refresh]);
  const limited = user?.allowed_channels != null;
  const remove = useRemove(viewer, accounts);
  const { jobs } = useDownloads();
  /** The server's file of a saved video: the library's, or its download's. */
  const fileUrl = (item: OfflineItem): string | null => {
    if (conn.status === "offline") return null;
    if (item.videoId > 0) return downloadFileUrl(item.videoId);
    const job = jobs.find((j) => j.id === -item.videoId);
    return job?.status === "completed" ? deviceDownloadFileUrl(job.id) : null;
  };
  const [quota, setQuota] = useState<{ usage?: number; quota?: number } | null>(
    null
  );

  const doneCount = snap.items.filter((i) => i.status === "complete").length;
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const est = await navigator.storage?.estimate?.();
        if (!cancelled && est) setQuota({ usage: est.usage, quota: est.quota });
      } catch {
        /* unavailable */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [snap.items.length, doneCount]);

  const { active, done, totalBytes } = useMemo(() => {
    const done = snap.items.filter((i) => i.status === "complete");
    return {
      // The one that runs, those that need a look, then the rest in turn.
      active: snap.items
        .filter((i) => i.status !== "complete")
        .sort(
          (a, b) =>
            ACTIVE_ORDER.indexOf(a.status) - ACTIVE_ORDER.indexOf(b.status) ||
            a.createdAt - b.createdAt
        ),
      done: done.sort((a, b) => (b.completedAt ?? 0) - (a.completedAt ?? 0)),
      totalBytes: done.reduce((n, i) => n + i.totalBytes, 0),
    };
  }, [snap.items]);

  const full = active.length > FULL_ROWS ? active.slice(0, 1) : active;
  const waiting = active.slice(full.length);

  const me = viewer === undefined ? undefined : accounts.get(viewer);
  const needsUnlockSetup =
    !!me &&
    !me.shareDownloads &&
    !me.verifier &&
    snap.items.some((i) => i.owner === viewer);

  const used = (
    <p
      data-horde="offline-storage"
      className="shrink-0 text-xs tabular-nums text-muted"
    >
      {quota?.usage != null && quota.quota
        ? `${formatSize(quota.usage) || "0 B"} / ${formatSize(quota.quota)} used`
        : `${formatSize(totalBytes) || "0 B"} used`}
    </p>
  );

  return (
    <div
      data-horde="offline-page"
      className="mx-auto w-full max-w-[1600px] px-4 py-4 sm:px-6"
    >
      {embedded ? (
        conn.status === "offline" ? (
          <div className="ui-panel mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3">
            <p className="min-w-0 flex-1 text-sm text-gray-200">
              You’re offline — showing videos downloaded to this device.
            </p>
            <button
              className={btn}
              disabled={conn.reconnecting}
              onClick={() => void connectivity.reconnect()}
            >
              {conn.reconnecting ? "Reconnecting…" : "Reconnect"}
            </button>
          </div>
        ) : null
      ) : (
        <div className="mb-5 flex items-baseline justify-between gap-3">
          <h1 className="text-xl font-semibold text-gray-100">
            Offline videos
          </h1>
          {used}
        </div>
      )}
      {embedded && <div className="mb-5 flex justify-end">{used}</div>}

      <PrivateDownloadsNotice groups={snap.hidden} />

      {needsUnlockSetup ? (
        <div
          data-horde="offline-unlock-hint"
          className="ui-panel mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
        >
          <p className="min-w-0 flex-1 text-sm text-gray-200">
            Offline unlock isn’t set up for your private downloads. If someone
            else is signed in on this device and you have no connection, you
            won’t be able to open them.
          </p>
          {conn.status !== "offline" && viewer !== undefined ? (
            <button
              type="button"
              className={btn}
              onClick={() => deviceAccounts.requestSetup(viewer)}
            >
              Set up offline unlock
            </button>
          ) : null}
        </div>
      ) : null}

      {snap.unsupported ? (
        <div className="ui-panel rounded-lg border border-warning/30 bg-ink-900 p-4">
          <p className="mb-2 font-medium text-gray-100">
            Offline downloads aren’t available on this connection
          </p>
          <HttpsHelp />
        </div>
      ) : null}

      {!snap.unsupported && snap.ready && snap.items.length === 0 ? (
        <div className="py-16 text-center">
          <p className="text-lg text-gray-200">
            {snap.hidden.some((group) => group.count > 0)
              ? "No downloads for this account yet"
              : limited
                ? "Nothing saved here that you can watch"
                : "No downloads yet"}
          </p>
          <p className="mt-1 text-sm text-muted">
            Tap Download on any video to save it for offline viewing.
          </p>
        </div>
      ) : null}

      {active.length > 0 ? (
        <section className="mb-8">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-400">
              Downloading
              {waiting.length > 0 && (
                <span className="font-normal text-muted"> {active.length}</span>
              )}
            </h2>
            {active.some(
              (i) => i.status === "downloading" || i.status === "queued"
            ) && (
              <p className="text-xs text-muted">
                Keep Horde open until downloads finish.
              </p>
            )}
          </div>
          <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {full.map((item) => (
              <DownloadingRow
                key={item.videoId}
                item={item}
                liveBytes={snap.liveBytes}
                savedByLabel={savedBy(item, viewer, accounts)}
                onRemove={remove}
              />
            ))}
          </ul>
          {waiting.length > 0 && (
            <ul
              aria-label="Waiting to download"
              className="ui-panel mt-3 max-h-80 overflow-y-auto rounded-lg border border-ink-700 bg-ink-900 p-1.5"
            >
              {waiting.map((item) => (
                <WaitingRow key={item.videoId} item={item} onRemove={remove} />
              ))}
            </ul>
          )}
        </section>
      ) : null}

      {done.length > 0 ? (
        <section aria-label="Downloaded">
          <ul className="grid grid-cols-1 gap-x-4 gap-y-6 min-[480px]:grid-cols-2 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
            {done.map((item) => (
              <DownloadedCard
                key={item.videoId}
                item={item}
                positionSec={positions.get(item.videoId) ?? 0}
                savedByLabel={savedBy(item, viewer, accounts)}
                fileUrl={fileUrl(item)}
                onRemove={remove}
              />
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
