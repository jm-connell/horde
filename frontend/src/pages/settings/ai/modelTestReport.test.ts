import { describe, expect, it } from "vitest";
import {
  headline,
  jobsOf,
  modelsOf,
  needsClip,
  overall,
  rankText,
  recommend,
  recordsOf,
  rowIds,
} from "./modelTestReport";

describe("model test report", () => {
  it("lists a report's jobs in a fixed order", () => {
    const results = {
      a: { help: {}, ask: {}, categories: {} },
      b: { ask: {}, help: {} },
    };
    expect(jobsOf(results)).toEqual(["ask", "help", "categories"]);
  });

  it("reads each job's headline score", () => {
    expect(headline("summary", { metrics: { coverage: 0.8 } })).toEqual({
      score: 0.8,
      extra: "",
    });
    expect(
      headline("search", {
        metrics: { hybrid: { all: { top1: 0.4, top3: 0.6, top10: 0.9 } } },
      })
    ).toEqual({ score: 0.6, extra: "first 40% · top 10 90%" });
    // A job that failed, or a model that has not run it, has no score.
    expect(headline("tags", { error: "rate limited" })).toEqual({
      score: null,
      extra: "",
    });
    expect(headline("tags", undefined)).toEqual({ score: null, extra: "" });
  });

  it("scores Ask by the judge alone, saying when it graded less", () => {
    const answers = { n: 4, score: 0.75 };
    expect(
      headline("ask", { metrics: { answers, judged: { n: 4, read: 1 } } })
    ).toEqual({ score: 0.75, extra: "" });
    expect(
      headline("ask", { metrics: { answers, judged: { n: 2, read: 0.5 } } })
    ).toEqual({ score: 0.75, extra: "50% not graded" });
    // No judge, or one that graded nothing: no score, and nothing stands in.
    const unscored = { answers: { n: 4 } };
    expect(
      headline("ask", { metrics: { ...unscored, judged: { n: 0, read: 0 } } })
    ).toEqual({ score: null, extra: "not graded" });
    expect(headline("ask", { metrics: unscored })).toEqual({
      score: null,
      extra: "not graded",
    });
  });

  it("scores the questions about Horde by the judge too", () => {
    // Over every answer graded: those about Horde and about the asker's own
    // things alike, as the share not graded is.
    const metrics = {
      answers: { n: 12, real: 1, score: 1 },
      my_data: { n: 8, real: 1, score: 0 },
      overall: { n: 20, score: 0.6 },
      judged: { n: 20, read: 0.9 },
    };
    expect(headline("help", { metrics })).toEqual({
      score: 0.6,
      extra: "10% not graded",
    });
    // How many answers offered only real buttons is not their score.
    expect(
      headline("help", {
        metrics: { answers: { n: 2, real: 1 }, overall: { n: 2 } },
      })
    ).toEqual({ score: null, extra: "not graded" });
  });

  it("finds a job's items under the name it keeps them", () => {
    expect(recordsOf("summary", { videos: { v1: {} } })).toEqual({ v1: {} });
    expect(recordsOf("search", { queries: { q: {} } })).toEqual({ q: {} });
    expect(recordsOf("duplicates", { pairs: { p: {} } })).toEqual({ p: {} });
    expect(recordsOf("discovery", { groups: { g: {} } })).toEqual({ g: {} });
    expect(recordsOf("help", { questions: { h: {} } })).toEqual({ h: {} });
    expect(recordsOf("tags", { error: "boom" })).toEqual({});
  });

  it("takes every model's items, in the order first seen", () => {
    expect(rowIds([{ v2: {}, v1: {} }, undefined, { v1: {}, v3: {} }])).toEqual(
      ["v2", "v1", "v3"]
    );
  });

  it("says where the right video ranked", () => {
    expect(rankText(1)).toBe("1st");
    expect(rankText(2)).toBe("2nd");
    expect(rankText(3)).toBe("3rd");
    expect(rankText(11)).toBe("11th");
    expect(rankText(22)).toBe("22nd");
    expect(rankText(null)).toBe("not found");
  });

  it("clips long output", () => {
    expect(needsClip("short")).toBe(false);
    expect(needsClip(Array(13).fill("line").join("\n"))).toBe(true);
    expect(needsClip("word ".repeat(400))).toBe(true);
  });
});

describe("a report's models", () => {
  it("are the report's own, else the run's", () => {
    expect(modelsOf({ models: ["b", 3, "a"] }, ["x"])).toEqual(["b", "a"]);
    expect(modelsOf({}, ["x"])).toEqual(["x"]);
    expect(modelsOf({ models: [] }, ["x"])).toEqual(["x"]);
  });
});

describe("the model to use", () => {
  const report = (
    results: Record<string, Record<string, unknown>>,
    cost: Record<string, number> = {}
  ) => ({ results, cost_usd: cost });
  const summary = (coverage: number) => ({ metrics: { coverage } });
  const tags = (topics: number) => ({ metrics: { topics } });

  it("scores each model by the mean of its jobs, a failed job as 0", () => {
    const scores = overall(
      report(
        {
          a: { summary: summary(0.8), tags: tags(0.6) },
          b: { summary: summary(0.9), tags: { error: "rate limited" } },
        },
        { a: 0.02, b: 0.01 }
      ),
      ["a", "b"]
    );
    expect(scores).toEqual([
      { model: "a", score: 0.7, cost: 0.02 },
      { model: "b", score: 0.45, cost: 0.01 },
    ]);
  });

  it("leaves out a job that a model has no score for", () => {
    // Without an embedding model, an Assistant run has no Ask for anyone.
    const scores = overall(
      report({
        a: { summary: summary(0.8), tags: {} },
        b: { summary: summary(0.6) },
      }),
      ["a", "b"]
    );
    expect(scores.map((s) => s.score)).toEqual([0.8, 0.6]);
    expect(scores.map((s) => s.cost)).toEqual([null, null]);
  });

  it("picks the cheapest model within 5 points of the best", () => {
    const pick = recommend(
      [
        { model: "openai/luna", score: 0.84, cost: 0.12 },
        { model: "z-ai/flash", score: 0.81, cost: 0.04 },
        { model: "x/cheap", score: 0.7, cost: 0.01 },
      ],
      "openai/luna"
    );
    expect(pick).toEqual({
      model: "z-ai/flash",
      reason:
        "About as good as luna (81% vs 84%), for $0.040 instead of $0.120.",
    });
  });

  it("says as good when the scores round the same", () => {
    const pick = recommend(
      [
        { model: "a", score: 0.842, cost: 0.12 },
        { model: "b", score: 0.838, cost: 0.04 },
      ],
      "a"
    );
    expect(pick?.reason).toBe(
      "As good as a (84%), for $0.040 instead of $0.120."
    );
  });

  it("picks the best score when the cheaper models are further behind", () => {
    const pick = recommend(
      [
        { model: "a", score: 0.9, cost: 0.1 },
        { model: "b", score: 0.8, cost: 0.01 },
      ],
      "b"
    );
    expect(pick).toEqual({ model: "a", reason: "Best score." });
  });

  it("counts costs within 10% as the same, so the better score wins", () => {
    // Models priced alike differ by a reply's length or the provider
    // OpenRouter picked: that is no reason to give up four points.
    const pick = recommend(
      [
        { model: "a/better", score: 0.84, cost: 0.1201 },
        { model: "b/worse", score: 0.8, cost: 0.1199 },
        { model: "c/close", score: 0.82, cost: 0.11 },
      ],
      undefined
    );
    expect(pick).toEqual({ model: "a/better", reason: "Best score." });
  });

  it("picks a model 10% cheaper or more, the better of those first", () => {
    const pick = recommend(
      [
        { model: "a", score: 0.84, cost: 0.1 },
        { model: "b", score: 0.83, cost: 0.09 },
        { model: "c", score: 0.8, cost: 0.085 },
      ],
      undefined
    );
    expect(pick?.model).toBe("b");
  });

  it("gives a tie to the model in use", () => {
    const scores = [
      { model: "a", score: 0.8, cost: 0.02 },
      { model: "b", score: 0.8, cost: 0.02 },
    ];
    expect(recommend(scores, "b")?.model).toBe("b");
    expect(recommend(scores, "a")?.model).toBe("a");
  });

  it("picks the best score when a model's cost is unknown", () => {
    const pick = recommend(
      [
        { model: "a", score: 0.82, cost: null },
        { model: "b", score: 0.8, cost: 0.01 },
      ],
      undefined
    );
    expect(pick).toEqual({ model: "a", reason: "Best score." });
  });

  it("picks the better of two free models", () => {
    const pick = recommend(
      [
        { model: "a", score: 0.78, cost: 0 },
        { model: "b", score: 0.8, cost: 0 },
      ],
      "a"
    );
    expect(pick).toEqual({ model: "b", reason: "Best score." });
  });

  it("says when only one model was tested", () => {
    expect(recommend([{ model: "a", score: 0.5, cost: 0.01 }], "a")).toEqual({
      model: "a",
      reason: "Only model tested.",
    });
  });

  it("recommends none when no model scored", () => {
    expect(
      recommend(
        [
          { model: "a", score: 0, cost: 0.01 },
          { model: "b", score: null, cost: null },
        ],
        "a"
      )
    ).toBeNull();
  });
});
