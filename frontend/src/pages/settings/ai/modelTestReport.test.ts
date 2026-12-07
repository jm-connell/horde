import { describe, expect, it } from "vitest";
import {
  headline,
  jobsOf,
  needsClip,
  rankText,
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
    expect(headline("ask", { metrics: { answers: { right: 0.5 } } })).toEqual({
      score: 0.5,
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
