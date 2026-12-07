import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../../api";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { useConfirm } from "../../../context/ConfirmContext";
import {
  useBackupStatus,
  useCopyingBack,
  useLastRestore,
  useRestoreQueue,
  useRestoreReport,
} from "../../../queries/backup";
import { queryKeys } from "../../../queries/keys";
import { invalidateAfterTrashChange } from "../../../queries/trash";
import type { RestoreReason, RestoreReasonCounts } from "../../../types";
import { useSettingsPage } from "../context";
import { CHIP, CHIP_ACTIVE } from "../constants";
import {
  formatBackupDate,
  formatBackupSize,
  reportItemLabel,
  restoreReasonTitle,
} from "./backupFormat";

const REASONS: RestoreReason[] = [
  "unrecoverable",
  "not_queued",
  "downloading",
  "failed",
];
/** Ids per bulk delete (the server's limit). */
const DELETE_CHUNK = 1000;

function total(counts: RestoreReasonCounts): number {
  return REASONS.reduce((sum, r) => sum + counts[r], 0);
}

function plural(n: number, one: string, many: string): string {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

function MediaCopy() {
  const copy = useBackupStatus().data?.media_restore;
  if (!copy) return null;
  const progress = `${copy.done.toLocaleString()} of ${copy.total.toLocaleString()}${
    copy.failed ? `, ${copy.failed.toLocaleString()} failed` : ""
  }`;
  return (
    <div className="text-xs text-muted" role="status">
      <p>
        {copy.running
          ? `Copying video files from the backup: ${progress}`
          : `Video files copied from the backup: ${progress}`}
      </p>
      {copy.error ? <p className="text-danger">{copy.error}</p> : null}
    </div>
  );
}

/** After a restore: which videos have no file, why, and what to do about them. */
export default function LastRestoreReport() {
  const { showToast, showError } = useSettingsPage();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const last = useLastRestore();
  const [reason, setReason] = useState<RestoreReason | null>(null);
  const report = useRestoreReport(reason, !!last.data && !last.data.error);
  const queue = useRestoreQueue();
  const copying = useCopyingBack();
  const [removing, setRemoving] = useState(false);

  const restore = last.data;
  if (!restore) return null;
  if (restore.error) {
    return (
      <p className="text-xs text-danger">
        The restore on {formatBackupDate(restore.at)} didn't finish:{" "}
        {restore.error}. Horde kept the data it had before.
      </p>
    );
  }

  const counts = report.counts;
  const sizes = report.sizes;
  const shown = counts ? (reason ? counts[reason] : total(counts)) : 0;

  const runQueue = async (onlyFailed: boolean) => {
    try {
      const { queued } = await queue.mutateAsync(onlyFailed);
      showToast(
        queued
          ? `Queued ${plural(queued, "video", "videos")} to download`
          : "Nothing to queue"
      );
    } catch (err) {
      showError(`Could not queue the downloads: ${describeError(err)}`);
    }
  };

  const remove = async () => {
    const ok = await confirm({
      title: `Remove ${plural(shown, "video", "videos")} from the library?`,
      body: "Their library entries go, with the watch history and notes on them. They have no files to delete.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    setRemoving(true);
    try {
      const ids = await api.restoreReportIds(reason);
      for (let i = 0; i < ids.length; i += DELETE_CHUNK) {
        await api.bulkDeleteVideos(ids.slice(i, i + DELETE_CHUNK), false);
      }
      showToast(`Removed ${plural(ids.length, "video", "videos")}`);
    } catch (err) {
      showError(`Could not remove the videos: ${describeError(err)}`);
    } finally {
      setRemoving(false);
      invalidateAfterTrashChange(queryClient);
      void queryClient.invalidateQueries({ queryKey: queryKeys.backup.all });
    }
  };

  return (
    <div className="space-y-3">
      <p className="text-xs text-muted">
        Restored {formatBackupDate(restore.at)} from a backup made{" "}
        {formatBackupDate(restore.backup_created_at)} by Horde{" "}
        {restore.horde_version}.
      </p>
      <MediaCopy />
      {report.isError ? (
        <p className="text-xs text-danger">
          Could not load the report: {describeError(report.error)}
        </p>
      ) : null}
      {counts && total(counts) === 0 ? (
        <p className="text-xs text-muted">Every restored video is on disk.</p>
      ) : null}
      {counts && total(counts) > 0 ? (
        <>
          <div
            className="flex flex-wrap gap-2"
            role="group"
            aria-label="Show videos"
          >
            <button
              type="button"
              aria-pressed={reason === null}
              className={reason === null ? CHIP_ACTIVE : CHIP}
              onClick={() => setReason(null)}
            >
              All ({total(counts).toLocaleString()})
            </button>
            {REASONS.filter((r) => counts[r] > 0).map((r) => (
              <button
                key={r}
                type="button"
                aria-pressed={reason === r}
                className={reason === r ? CHIP_ACTIVE : CHIP}
                onClick={() => setReason(r)}
              >
                {restoreReasonTitle(r)} ({counts[r].toLocaleString()})
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={button("primary", "sm")}
              disabled={!counts.not_queued || queue.isPending || copying}
              onClick={() => void runQueue(false)}
            >
              Queue all ({counts.not_queued.toLocaleString()}
              {sizes?.not_queued
                ? `, about ${formatBackupSize(sizes.not_queued)}`
                : ""}
              )
            </button>
            <button
              type="button"
              className={button("secondary", "sm")}
              disabled={!counts.failed || queue.isPending || copying}
              onClick={() => void runQueue(true)}
            >
              Retry failed ({counts.failed.toLocaleString()})
            </button>
            <Link to="/?missing=1" className={button("secondary", "sm")}>
              Show in library
            </Link>
            <button
              type="button"
              className={button("danger", "sm")}
              disabled={!shown || removing}
              onClick={() => void remove()}
            >
              {removing ? "Removing…" : "Remove from library…"}
            </button>
          </div>
          {copying ? (
            <p className="text-xs text-muted">
              Queuing waits until the video files from the backup are copied
              back.
            </p>
          ) : null}
          <ul className="divide-y divide-ink-700 rounded-lg border border-ink-700">
            {report.items.map((item) => (
              <li key={item.video_id} className="px-3 py-2">
                <span className="block truncate text-sm text-gray-200">
                  {item.title}
                </span>
                <span className="block text-xs text-muted">
                  {item.channel ? `${item.channel} · ` : ""}
                  {reportItemLabel(item)}
                  {item.size ? ` · ${formatBackupSize(item.size)}` : ""}
                </span>
              </li>
            ))}
          </ul>
          {report.hasNextPage ? (
            <button
              type="button"
              className={button("quiet", "sm")}
              disabled={report.isFetchingNextPage}
              onClick={() => void report.fetchNextPage()}
            >
              {report.isFetchingNextPage ? "Loading…" : "Show more"}
            </button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
