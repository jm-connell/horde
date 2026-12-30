import type {
  MonitoringToken,
  MonitoringTokenCreated,
  ServerLogLevel,
  ServerLogPage,
  StorageStats,
  SystemActivity,
  SystemStats,
  UpdateCheck,
  UpdateControl,
} from "../types";
import { type ReadOptions, request } from "./client";
import { withBase } from "../basePath";

/** Where the whole server log downloads as text (administrators only). */
export const SERVER_LOG_DOWNLOAD_URL = withBase("/api/system/logs/download");

export interface ServerLogParams {
  level: ServerLogLevel;
  q: string;
  requestId: string | null;
  jobId: string | null;
  /** Older lines: the `next_cursor` of the page before. */
  cursor?: string | null;
  /** Only lines newer than this `seq`. */
  after?: number | null;
  limit?: number;
}

export const systemApi = {
  /** Whether the read-only monitoring token exists (administrators only). */
  getMonitoringToken(opts?: ReadOptions): Promise<MonitoringToken> {
    return request<MonitoringToken>("/api/system/monitoring-token", opts);
  },

  /** Make the monitoring token; the response is the only place it can be read. */
  createMonitoringToken(): Promise<MonitoringTokenCreated> {
    return request<MonitoringTokenCreated>("/api/system/monitoring-token", {
      method: "POST",
    });
  },

  /** Replace the monitoring token; the old one stops working at once. */
  rotateMonitoringToken(): Promise<MonitoringTokenCreated> {
    return request<MonitoringTokenCreated>(
      "/api/system/monitoring-token/rotate",
      { method: "POST" }
    );
  },

  revokeMonitoringToken(): Promise<void> {
    return request<void>("/api/system/monitoring-token", { method: "DELETE" });
  },

  /** The server log, newest line first (administrators only). */
  serverLog(
    params: ServerLogParams,
    opts?: ReadOptions
  ): Promise<ServerLogPage> {
    const q = new URLSearchParams({ level: params.level });
    if (params.q) q.set("q", params.q);
    if (params.requestId) q.set("request_id", params.requestId);
    if (params.jobId) q.set("job_id", params.jobId);
    if (params.cursor) q.set("cursor", params.cursor);
    if (params.after != null) q.set("after", String(params.after));
    if (params.limit) q.set("limit", String(params.limit));
    return request<ServerLogPage>(`/api/system/logs?${q}`, opts);
  },

  storageStats(opts?: ReadOptions): Promise<StorageStats> {
    return request<StorageStats>("/api/stats/storage", opts);
  },

  getSystemStats(opts?: ReadOptions): Promise<SystemStats> {
    return request<SystemStats>("/api/system/stats", opts);
  },

  getSystemActivity(opts?: ReadOptions): Promise<SystemActivity> {
    return request<SystemActivity>("/api/system/activity", opts);
  },

  checkUpdates(refresh = false): Promise<UpdateCheck> {
    const qs = refresh ? "?refresh=true" : "";
    return request<UpdateCheck>(`/api/updates${qs}`);
  },

  updateControl(opts?: ReadOptions): Promise<UpdateControl> {
    return request<UpdateControl>("/api/system/update", opts);
  },

  requestUpdate(): Promise<UpdateControl> {
    return request<UpdateControl>("/api/system/update", { method: "POST" });
  },

  cancelUpdate(): Promise<UpdateControl> {
    return request<UpdateControl>("/api/system/update/cancel", {
      method: "POST",
    });
  },
};
