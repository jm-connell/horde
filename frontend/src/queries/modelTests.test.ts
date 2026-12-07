import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import type { EstimateRequest, ModelTestEstimate } from "../types";
import { ESTIMATE_DEBOUNCE_MS, estimateQuery } from "./modelTests";

const ONE: EstimateRequest = {
  runs: [{ setting: "background", models: ["m/one"] }],
};
const TWO: EstimateRequest = {
  runs: [{ setting: "background", models: ["m/one", "m/two"] }],
};
const PRICED: ModelTestEstimate = { low_usd: 0.01, high_usd: 0.02, lines: [] };

describe("the model test estimate", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("asks once for two quick changes, for the last one", async () => {
    const ask = vi.spyOn(api, "estimateModelTests").mockResolvedValue(PRICED);
    const observer = new QueryObserver(new QueryClient(), estimateQuery(ONE));
    const stop = observer.subscribe(() => undefined);
    await vi.advanceTimersByTimeAsync(ESTIMATE_DEBOUNCE_MS / 4);
    observer.setOptions(estimateQuery(TWO));
    await vi.advanceTimersByTimeAsync(ESTIMATE_DEBOUNCE_MS);
    expect(ask).toHaveBeenCalledTimes(1);
    expect(ask.mock.calls[0][0]).toEqual(TWO);
    expect(observer.getCurrentResult().data).toEqual(PRICED);
    stop();
  });

  it("asks for each choice that is kept past the pause", async () => {
    const ask = vi.spyOn(api, "estimateModelTests").mockResolvedValue(PRICED);
    const observer = new QueryObserver(new QueryClient(), estimateQuery(ONE));
    const stop = observer.subscribe(() => undefined);
    await vi.advanceTimersByTimeAsync(ESTIMATE_DEBOUNCE_MS);
    observer.setOptions(estimateQuery(TWO));
    await vi.advanceTimersByTimeAsync(ESTIMATE_DEBOUNCE_MS);
    expect(ask.mock.calls.map(([body]) => body)).toEqual([ONE, TWO]);
    stop();
  });
});
