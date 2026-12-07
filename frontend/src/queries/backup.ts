import { useMemo } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import type {
  BackupSettingsUpdate,
  BackupStatus,
  RestoreReason,
  RestoreReportItem,
  RestoreReportPage,
} from "../types";
import { queryKeys } from "./keys";

/** Rows per "Show more" in the restore report. */
export const RESTORE_REPORT_PAGE_SIZE = 50;
/** How often the page asks for progress while a backup or a copy-back runs. */
const BUSY_POLL_MS = 2_000;

const NO_ITEMS: RestoreReportItem[] = [];

/** Size of a backup in each of the three modes. */
export function useBackupEstimate(enabled = true) {
  return useQuery({
    queryKey: queryKeys.backup.estimate,
    queryFn: ({ signal }) => api.backupEstimate({ signal }),
    enabled,
    staleTime: 60_000,
  });
}

export function useBackupSettings() {
  return useQuery({
    queryKey: queryKeys.backup.settings,
    queryFn: ({ signal }) => api.backupSettings({ signal }),
  });
}

export function useSaveBackupSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: BackupSettingsUpdate) => api.updateBackupSettings(body),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.backup.settings, saved);
    },
  });
}

function isBusy(status: BackupStatus | undefined): boolean {
  return !!status?.running || !!status?.media_restore;
}

/** The last automatic backup, a run in progress and the copy-back of restored files. */
export function useBackupStatus() {
  return useQuery({
    queryKey: queryKeys.backup.status,
    queryFn: ({ signal }) => api.backupStatus({ signal }),
    refetchInterval: (query) =>
      isBusy(query.state.data) ? BUSY_POLL_MS : false,
  });
}

export function useRunBackupNow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.runBackupNow(),
    onSuccess: (status) => {
      queryClient.setQueryData(queryKeys.backup.status, status);
    },
  });
}

/** The last restore on this install (administrators); null when there was none. */
export function useLastRestore() {
  const { isAdmin } = useAuth();
  return useQuery({
    queryKey: queryKeys.backup.lastRestore,
    queryFn: ({ signal }) => api.lastRestore({ signal }),
    enabled: isAdmin,
  });
}

export function useDismissRestore() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.dismissRestore(),
    onSuccess: (last) => {
      queryClient.setQueryData(queryKeys.backup.lastRestore, last);
    },
  });
}

/** The videos a restore left without a file, one page at a time. */
export function useRestoreReport(reason: RestoreReason | null, enabled = true) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.backup.report(reason),
    queryFn: ({ pageParam, signal }) =>
      api.restoreReportPage({
        reason,
        cursor: pageParam,
        limit: RESTORE_REPORT_PAGE_SIZE,
        signal,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (last: RestoreReportPage) =>
      last.next_cursor ?? undefined,
    enabled,
    staleTime: 0,
  });
  const items = useMemo(
    () => query.data?.pages.flatMap((p) => p.items) ?? NO_ITEMS,
    [query.data]
  );
  const first = query.data?.pages[0];
  return { ...query, items, counts: first?.counts, sizes: first?.sizes };
}

/** Queue every restored video not queued yet, or (`onlyFailed`) retry the failed ones. */
export function useRestoreQueue() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (onlyFailed: boolean) => api.queueRestored(onlyFailed),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.backup.reportAll,
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.backup.lastRestore,
      });
    },
  });
}
