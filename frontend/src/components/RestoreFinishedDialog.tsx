import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { describeError } from "../apiErrors";
import { useToast } from "../context/ToastContext";
import {
  describeRestoredCounts,
  queueAllPrompt,
} from "../pages/settings/system/backupFormat";
import {
  useCopyingBack,
  useDismissRestore,
  useLastRestore,
  useRestoreQueue,
  useRestoreReport,
} from "../queries/backup";
import ConfirmDialog from "./ConfirmDialog";

const BACKUP_SETTINGS = "/settings?tab=system&find=backup";

/**
 * Once after a restore, for administrators: what came back, and whether to
 * download again the videos it left without a file. It waits while the
 * restore still copies video files back, and either answer dismisses it.
 */
export default function RestoreFinishedDialog() {
  const restore = useLastRestore().data;
  const unanswered = !!restore && !restore.answered;
  const copying = useCopyingBack(unanswered);
  const failed = !!restore?.error;
  const report = useRestoreReport(null, unanswered && !copying && !failed);
  const queue = useRestoreQueue();
  const dismiss = useDismissRestore();
  const navigate = useNavigate();
  const { showToast, showError } = useToast();
  // Closed here even when the server could not record the answer.
  const [closed, setClosed] = useState(false);

  if (!restore || !unanswered || copying || closed) return null;
  if (!failed && report.isPending) return null;

  const close = () => {
    setClosed(true);
    dismiss.mutate(undefined, {
      onError: (err) =>
        showError(`Could not save your answer: ${describeError(err)}`),
    });
  };
  const openSettings = () => {
    close();
    navigate(BACKUP_SETTINGS);
  };
  const queueAll = async () => {
    try {
      const { queued } = await queue.mutateAsync(false);
      showToast(
        `Queued ${queued.toLocaleString()} ${queued === 1 ? "video" : "videos"} to download`
      );
      close();
    } catch (err) {
      showError(`Could not queue the downloads: ${describeError(err)}`);
    }
  };

  if (failed) {
    return (
      <ConfirmDialog
        title="The restore didn't finish"
        body={`${restore.error}. Horde kept the data it had before.`}
        confirmLabel="Open Backup settings"
        cancelLabel="Close"
        onCancel={close}
        onConfirm={openSettings}
      />
    );
  }

  const counts = report.counts;
  const sizes = report.sizes;
  const toQueue = counts?.not_queued ?? 0;
  const unrecoverable = counts?.unrecoverable ?? 0;
  // From the report, not the restore's own count: files copied back since
  // are on disk now.
  const missing = counts
    ? counts.unrecoverable +
      counts.not_queued +
      counts.downloading +
      counts.failed
    : restore.missing;
  const body = (
    <div className="space-y-2">
      <p>Horde brought back {describeRestoredCounts(restore.counts)}.</p>
      {missing === 0 ? <p>Every video's file is on disk.</p> : null}
      {toQueue > 0 ? (
        <p>{queueAllPrompt(toQueue, sizes?.not_queued ?? 0)}</p>
      ) : null}
      {unrecoverable > 0 ? (
        <p className="text-xs text-muted">
          {unrecoverable.toLocaleString()}{" "}
          {unrecoverable === 1 ? "video can't" : "videos can't"} be downloaded
          again: Settings › System › Backup lists{" "}
          {unrecoverable === 1 ? "it" : "them"}.
        </p>
      ) : null}
      {report.isError ? (
        <p className="text-xs text-danger">
          Could not check which videos can be downloaded again:{" "}
          {describeError(report.error)}
        </p>
      ) : null}
    </div>
  );

  if (toQueue > 0) {
    return (
      <ConfirmDialog
        title="Restore finished"
        body={body}
        confirmLabel="Queue all"
        cancelLabel="Not now"
        busy={queue.isPending}
        busyLabel="Queuing…"
        onCancel={close}
        onConfirm={() => void queueAll()}
      />
    );
  }
  return (
    <ConfirmDialog
      title="Restore finished"
      body={body}
      confirmLabel={missing > 0 ? "Show the list" : "OK"}
      cancelLabel="Close"
      onCancel={close}
      onConfirm={missing > 0 ? openSettings : close}
    />
  );
}
