import { useMemo } from "react";
import {
  keepPreviousData,
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api } from "../api";
import type {
  EstimateRequest,
  ModelTestRun,
  ModelTestsOverview,
  StartRunsRequest,
  WriteTestSetRequest,
} from "../types";
import { queryKeys } from "./keys";

/** How long a choice must stay before its estimate is asked for. */
export const ESTIMATE_DEBOUNCE_MS = 400;
/** How often a queued or running job is looked at again. */
export const MODEL_TESTS_POLL_MS = 2_000;
/** Runs per "Show more". */
export const MODEL_TEST_RUNS_PAGE = 20;

const NO_RUNS: ModelTestRun[] = [];

/** A job that has not ended yet. */
export function isActive(run: Pick<ModelTestRun, "status">): boolean {
  return run.status === "queued" || run.status === "running";
}

/** Waits ``ms``, or rejects as soon as ``signal`` aborts. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    const stop = () => {
      clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, ms);
    signal.addEventListener("abort", stop, { once: true });
  });
}

/**
 * The estimate of ``body``, asked for once the choice has stayed for
 * ``ESTIMATE_DEBOUNCE_MS``: a newer choice takes the query's place, which
 * aborts the older one while it still waits, so quick changes ask once.
 */
export function estimateQuery(body: EstimateRequest) {
  return queryOptions({
    queryKey: queryKeys.modelTests.estimate(JSON.stringify(body)),
    queryFn: async ({ signal }) => {
      await pause(ESTIMATE_DEBOUNCE_MS, signal);
      return api.estimateModelTests(body, { signal });
    },
    staleTime: 60_000,
    retry: false,
  });
}

/** The estimate of ``body`` (nothing while it is null); the last one shows
 * while a new one is on its way. */
export function useModelTestEstimate(body: EstimateRequest | null) {
  return useQuery({
    ...estimateQuery(body ?? { runs: [] }),
    enabled: body !== null,
    placeholderData: keepPreviousData,
  });
}

/**
 * The test set, what each setting starts from and the runs, newest first.
 * Looked at again every ``MODEL_TESTS_POLL_MS`` while a job has not ended.
 */
export function useModelTests() {
  const query = useInfiniteQuery({
    queryKey: queryKeys.modelTests.overview,
    queryFn: ({ pageParam, signal }) =>
      api.modelTestsOverview(
        { cursor: pageParam, limit: MODEL_TEST_RUNS_PAGE },
        { signal }
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last: ModelTestsOverview) =>
      last.runs.next_cursor ?? undefined,
    refetchInterval: (q) =>
      q.state.data?.pages.some((page) => page.runs.items.some(isActive))
        ? MODEL_TESTS_POLL_MS
        : false,
  });
  const runs = useMemo(
    () => query.data?.pages.flatMap((page) => page.runs.items) ?? NO_RUNS,
    [query.data]
  );
  return { ...query, overview: query.data?.pages[0], runs };
}

/** The test set by video, with every key. */
export function useTestSet(enabled = true) {
  return useQuery({
    queryKey: queryKeys.modelTests.testSet,
    queryFn: ({ signal }) => api.modelTestSet({ signal }),
    enabled,
    staleTime: 0,
  });
}

/** A run and its report; looked at again while the run has not ended. */
export function useModelTestReport(id: number | null) {
  return useQuery({
    queryKey: queryKeys.modelTests.report(id ?? 0),
    queryFn: ({ signal }) => api.modelTestReport(id ?? 0, { signal }),
    enabled: id !== null,
    refetchInterval: (q) =>
      q.state.data && isActive(q.state.data.run) ? MODEL_TESTS_POLL_MS : false,
  });
}

function useRefresh() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: queryKeys.modelTests.overview }),
      client.invalidateQueries({ queryKey: queryKeys.modelTests.reports }),
    ]);
}

export function useWriteTestSet() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (body: WriteTestSetRequest) => api.writeTestSet(body),
    onSettled: refresh,
  });
}

export function useStartModelTests() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (body: StartRunsRequest) => api.startModelTests(body),
    onSettled: refresh,
  });
}

export function useCancelModelTest() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (id: number) => api.cancelModelTest(id),
    onSettled: refresh,
  });
}

export function useDeleteModelTest() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (id: number) => api.deleteModelTest(id),
    onSettled: refresh,
  });
}
