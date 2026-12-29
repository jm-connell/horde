import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { describeError } from "../apiErrors";
import { useToast } from "../context/ToastContext";
import { metadataSyncSummary } from "../metadataSync";
import { metadataSyncStatusQuery } from "../queries/status";
import { videoCount } from "../trash";

const POLL_MS = 1500;
/** The result takes the place of "Syncing...". */
const TOAST_KEY = "metadata-sync";

/**
 * Start a metadata resync (`videoIds` left out means the whole library) and say
 * what came of it: the server does the work in the background, so the answer to
 * the request itself knows no results. `start` resolves to whether it started.
 */
export function useMetadataResync(onFinished?: () => void) {
  const { showToast, showError } = useToast();
  const queryClient = useQueryClient();
  const [syncing, setSyncing] = useState(false);

  const report = async () => {
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      const status = await queryClient.fetchQuery({
        ...metadataSyncStatusQuery(),
        staleTime: 0,
      });
      if (status.running) continue;
      const show = status.done && !status.failed ? showToast : showError;
      show(metadataSyncSummary(status), { key: TOAST_KEY });
      onFinished?.();
      return;
    }
  };

  const start = async (
    videoIds?: number[],
    fields?: string[]
  ): Promise<boolean> => {
    if (syncing) return false;
    setSyncing(true);
    try {
      const result = await api.refreshMetadataBulk(videoIds, fields);
      if (!result.started) {
        showToast(result.detail || "Could not start the metadata sync");
        setSyncing(false);
        return false;
      }
      showToast(`Syncing ${videoCount(result.total)} in the background`, {
        key: TOAST_KEY,
      });
    } catch (err) {
      showError(`Metadata sync failed: ${describeError(err)}`);
      setSyncing(false);
      return false;
    }
    void report()
      .catch((err: unknown) =>
        showError(`Could not follow the metadata sync: ${describeError(err)}`)
      )
      .finally(() => setSyncing(false));
    return true;
  };

  return { start, syncing };
}
