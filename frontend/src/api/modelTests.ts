import type {
  EstimateRequest,
  ModelTestEstimate,
  ModelTestReport,
  ModelTestRun,
  ModelTestRunPage,
  ModelTestsOverview,
  StartRunsRequest,
  TestSet,
  WriteTestSetRequest,
} from "../types";
import { type ReadOptions, request } from "./client";

const BASE = "/api/model-tests";

function postJson<T>(url: string, body: unknown, opts?: ReadOptions) {
  return request<T>(url, {
    ...opts,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Settings → AI → Compare models (admin only). */
export const modelTestsApi = {
  /** The test set, what each setting starts from, and the runs, newest first. */
  modelTestsOverview(
    params: { cursor?: string | null; limit?: number } = {},
    opts?: ReadOptions
  ): Promise<ModelTestsOverview> {
    const qs = new URLSearchParams();
    if (params.cursor) qs.set("cursor", params.cursor);
    if (params.limit) qs.set("limit", String(params.limit));
    const query = qs.toString();
    return request(query ? `${BASE}?${query}` : BASE, opts);
  },

  /** The test set by video, with every key. */
  modelTestSet(opts?: ReadOptions): Promise<TestSet> {
    return request(`${BASE}/test-set`, opts);
  },

  /** Queue writing a new test set; the current one stays until it is done. */
  writeTestSet(body: WriteTestSetRequest): Promise<ModelTestRun> {
    return postJson(`${BASE}/test-set`, body);
  },

  /** What the chosen jobs would cost. Changes nothing. */
  estimateModelTests(
    body: EstimateRequest,
    opts?: ReadOptions
  ): Promise<ModelTestEstimate> {
    return postJson(`${BASE}/estimate`, body, opts);
  },

  /** Queue one run per setting chosen. */
  startModelTests(body: StartRunsRequest): Promise<ModelTestRunPage> {
    return postJson(`${BASE}/runs`, body);
  },

  modelTestReport(id: number, opts?: ReadOptions): Promise<ModelTestReport> {
    return request(`${BASE}/runs/${id}`, opts);
  },

  cancelModelTest(id: number): Promise<ModelTestRun> {
    return request(`${BASE}/runs/${id}/cancel`, { method: "POST" });
  },

  deleteModelTest(id: number): Promise<void> {
    return request(`${BASE}/runs/${id}`, { method: "DELETE" });
  },
};
