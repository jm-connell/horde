import type {
  BackupEstimate,
  BackupMode,
  BackupSettings,
  BackupSettingsUpdate,
  BackupStatus,
  FoundBackup,
  LastRestore,
  PreparedRestore,
  RestoreReason,
  RestoreReportPage,
} from "../types";
import {
  ApiError,
  apiErrorFrom,
  collectPages,
  CSRF_HEADER,
  jsonInit,
  PAGE_SIZE,
  type ReadOptions,
  request,
} from "./client";
import { withBase } from "../basePath";

/**
 * Restore routes: the admin ones, or the first-run ones that work only while
 * no account exists (the restore panel on the create-admin screen).
 */
function restoreBase(firstRun: boolean): string {
  return firstRun ? "/api/backup/first-run" : "/api/backup/restore";
}

/** The passphrase field: left out when empty, so the server sees none. */
function withPassphrase<T extends object>(
  body: T,
  passphrase: string | null | undefined
): T & { passphrase?: string } {
  return passphrase ? { ...body, passphrase } : body;
}

export const backupApi = {
  backupEstimate(opts?: ReadOptions): Promise<BackupEstimate> {
    return request<BackupEstimate>("/api/backup/estimate", opts);
  },

  /**
   * A single-use link (valid for a minute) that streams the backup. The
   * passphrase goes in this POST body, never in the link.
   */
  async backupDownloadUrl(
    media: BackupMode,
    passphrase: string | null
  ): Promise<string> {
    const body = withPassphrase({ media }, passphrase);
    const res = await request<{ url: string }>(
      "/api/backup/download-token",
      jsonInit("POST", body)
    );
    return res.url;
  },

  backupSettings(opts?: ReadOptions): Promise<BackupSettings> {
    return request<BackupSettings>("/api/backup/settings", opts);
  },

  /** `passphrase` left out keeps the saved one; "" turns it off. */
  updateBackupSettings(body: BackupSettingsUpdate): Promise<BackupSettings> {
    return request<BackupSettings>(
      "/api/backup/settings",
      jsonInit("PUT", body)
    );
  },

  backupStatus(opts?: ReadOptions): Promise<BackupStatus> {
    return request<BackupStatus>("/api/backup/status", opts);
  },

  runBackupNow(): Promise<BackupStatus> {
    return request<BackupStatus>("/api/backup/run", { method: "POST" });
  },

  /**
   * Upload a backup file and check it. The reply is the preview; a wrong
   * passphrase or a broken file rejects with the server's `ApiError`.
   */
  uploadRestore(
    file: File,
    opts: {
      firstRun: boolean;
      passphrase?: string | null;
      onProgress?: (pct: number) => void;
      signal?: AbortSignal;
    }
  ): Promise<PreparedRestore> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", withBase(`${restoreBase(opts.firstRun)}/upload`));
      xhr.setRequestHeader(CSRF_HEADER, "1");
      xhr.upload.onprogress = (e) => {
        if (!opts.onProgress || !e.lengthComputable) return;
        opts.onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try {
            resolve(JSON.parse(xhr.responseText) as PreparedRestore);
          } catch {
            reject(new ApiError("The server sent a reply Horde can't read"));
          }
          return;
        }
        const resp = new Response(xhr.responseText, {
          status: xhr.status,
          statusText: xhr.statusText,
          headers: { "Content-Type": "application/json" },
        });
        void apiErrorFrom(resp).then(reject, reject);
      };
      xhr.onerror = () =>
        reject(new ApiError("The upload stopped: the connection was lost"));
      xhr.onabort = () =>
        reject(new DOMException("Upload cancelled", "AbortError"));
      opts.signal?.addEventListener("abort", () => xhr.abort(), { once: true });
      const form = new FormData();
      form.append("file", file);
      if (opts.passphrase) form.append("passphrase", opts.passphrase);
      xhr.send(form);
    });
  },

  /** The backups in a folder on the server, newest first. */
  scanRestoreFolder(folder: string, firstRun: boolean): Promise<FoundBackup[]> {
    return request<FoundBackup[]>(
      `${restoreBase(firstRun)}/scan`,
      jsonInit("POST", { folder })
    );
  },

  /** Check a backup found by `scanRestoreFolder`. */
  prepareRestore(
    path: string,
    passphrase: string | null,
    firstRun: boolean
  ): Promise<PreparedRestore> {
    return request<PreparedRestore>(
      `${restoreBase(firstRun)}/prepare`,
      jsonInit("POST", withPassphrase({ path }, passphrase))
    );
  },

  /** Start the restore: Horde restarts to swap the data in. */
  startRestore(
    id: string,
    firstRun: boolean
  ): Promise<{ restarting: boolean }> {
    return request<{ restarting: boolean }>(
      `${restoreBase(firstRun)}/start`,
      jsonInit("POST", { id })
    );
  },

  lastRestore(opts?: ReadOptions): Promise<LastRestore | null> {
    return request<LastRestore | null>("/api/backup/restore/last", opts);
  },

  /** Record that the admin answered the "Restore finished" question. */
  dismissRestore(): Promise<LastRestore | null> {
    return request<LastRestore | null>("/api/backup/restore/dismiss", {
      method: "POST",
    });
  },

  /** One page of the videos a restore left without a file, and why. */
  restoreReportPage(
    params: {
      reason?: RestoreReason | null;
      cursor?: string | null;
      limit?: number;
      signal?: AbortSignal;
    } = {}
  ): Promise<RestoreReportPage> {
    const qs = new URLSearchParams();
    if (params.reason) qs.set("reason", params.reason);
    if (params.cursor) qs.set("cursor", params.cursor);
    if (params.limit) qs.set("limit", String(params.limit));
    return request<RestoreReportPage>(
      `/api/backup/restore/report?${qs.toString()}`,
      params.signal ? { signal: params.signal } : undefined
    );
  },

  /** The ids of every video in the report, or of one reason. */
  async restoreReportIds(reason: RestoreReason | null): Promise<number[]> {
    const items = await collectPages(async (cursor) => {
      const page = await backupApi.restoreReportPage({
        reason,
        cursor,
        limit: PAGE_SIZE,
      });
      return { items: page.items, next_cursor: page.next_cursor ?? null };
    });
    return items.map((item) => item.video_id);
  },

  /** Queue every video not queued yet, or retry the failed ones. */
  queueRestored(onlyFailed: boolean): Promise<{ queued: number }> {
    return request<{ queued: number }>(
      "/api/backup/restore/queue",
      jsonInit("POST", { only_failed: onlyFailed })
    );
  },
};
