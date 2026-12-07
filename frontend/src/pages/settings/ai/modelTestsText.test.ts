import { describe, expect, it } from "vitest";
import type { ModelTestRun } from "../../../types";
import {
  chosenModels,
  costRange,
  judgesItself,
  progressText,
  providerHost,
  runCost,
  startingModels,
} from "./modelTestsText";

describe("model tests text", () => {
  it("says what a run cost against its estimate", () => {
    const run = (cost: number, low: number | null, high: number | null) =>
      runCost({
        cost_usd: cost,
        estimate_low_usd: low,
        estimate_high_usd: high,
      });
    expect(run(0.0019, 0.001, 0.004)).toBe(
      "cost $0.0019 (estimated about $0.0010, up to $0.0040)"
    );
    // Ollama: every line is free.
    expect(run(0, 0, 0)).toBe("free");
    // A provider that publishes no prices and reports no cost: not "$0".
    expect(run(0, null, null)).toBe("cost not reported by this provider");
    // Prices could not be read when it was queued, but the cost came back.
    expect(run(0.02, null, null)).toBe("cost $0.020");
  });

  it("starts each setting from the model in use and the recommended one", () => {
    const models = startingModels({
      writer: "w",
      judge: "j",
      settings: {
        embedding: { current: "e/one", recommended: "e/one" },
        background: { current: "b/one", recommended: "b/two" },
        assistant: { current: "", recommended: "" },
      },
    });
    expect(models).toEqual({
      embedding: ["e/one"],
      background: ["b/one", "b/two"],
      assistant: [],
    });
  });

  it("adds up the priced lines and says what is left out", () => {
    expect(
      costRange([
        { low_usd: 0.01, high_usd: 0.03, reason: null },
        { low_usd: 0.02, high_usd: 0.04, reason: null },
        { low_usd: null, high_usd: null, reason: "no price" },
      ])
    ).toBe("about $0.030, up to $0.070 (1 without a price)");
    expect(costRange([{ low_usd: 0, high_usd: 0, reason: "free" }])).toBe(
      "free"
    );
    expect(
      costRange([
        {
          low_usd: null,
          high_usd: null,
          reason: "this provider does not publish prices",
        },
      ])
    ).toBe("no price: this provider does not publish prices");
    expect(costRange([])).toBe("");
  });

  it("says one amount when both ends round to the same", () => {
    expect(
      costRange([{ low_usd: 0.00001, high_usd: 0.00003, reason: null }])
    ).toBe("about <$0.0001");
  });

  it("shows a running job's step", () => {
    const run = {
      status: "running",
      progress_step: "summary",
      progress_done: 3,
      progress_total: 12,
    } as ModelTestRun;
    expect(progressText(run)).toBe("summary 3/12");
    expect(progressText({ ...run, status: "done" })).toBe("");
  });

  it("sends each model once, without blank slots", () => {
    expect(
      chosenModels(["a/one", " a/one ", "", "  ", "b/two", "a/one"])
    ).toEqual(["a/one", "b/two"]);
  });

  it("sees when the judge would grade its own answers", () => {
    expect(judgesItself("a/one", "j/udge", ["a/one", "b/two"])).toBe(true);
    expect(judgesItself(" a/one ", "j/udge", ["a/one"])).toBe(true);
    expect(judgesItself("j/udge", "j/udge", ["a/one"])).toBe(false);
    // Left empty, the judge is the default one.
    expect(judgesItself("", "a/one", ["a/one"])).toBe(true);
    expect(judgesItself("", "j/udge", ["a/one"])).toBe(false);
  });

  it("names the provider's host", () => {
    expect(providerHost("https://openrouter.ai/api/v1")).toBe("openrouter.ai");
    expect(providerHost("")).toBe("your AI provider");
  });
});
