import { describe, expect, it } from "vitest";
import type { ModelTestRun } from "../../../types";
import {
  costRange,
  progressText,
  providerHost,
  startingModels,
} from "./modelTestsText";

describe("model tests text", () => {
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

  it("names the provider's host", () => {
    expect(providerHost("https://openrouter.ai/api/v1")).toBe("openrouter.ai");
    expect(providerHost("")).toBe("your AI provider");
  });
});
