import { describe, expect, it } from "vitest";
import {
  askVerdict,
  headline,
  jobsOf,
  judgeMissing,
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
    expect(headline("help", { metrics: { answers: { right: 0.5 } } })).toEqual({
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

  it("scores Ask by the judge, with the exact wording beside it", () => {
    const answers = { right: 0.25 };
    expect(
      headline("ask", { metrics: { answers, judged: { read: 1, right: 1 } } })
    ).toEqual({ score: 1, extra: "exact wording 25%" });
    expect(
      headline("ask", { metrics: { answers, judged: { read: 0.5, right: 1 } } })
    ).toEqual({ score: 1, extra: "the judge graded 50% · exact wording 25%" });
    // A judge that graded nothing leaves the exact check, said as such.
    expect(
      headline("ask", { metrics: { answers, judged: { read: 0, n: 0 } } })
    ).toEqual({ score: 0.25, extra: "exact wording; the judge graded none" });
    expect(headline("ask", { metrics: { answers } })).toEqual({
      score: 0.25,
      extra: "exact wording; the judge graded none",
    });
  });

  it("takes an Ask answer's verdict from the judge", () => {
    const judge = (verdict: string) => ({ verdict, facts: [true, false] });
    expect(askVerdict({ right: false, judge: judge("right") })).toBe("right");
    expect(askVerdict({ right: true, judge: judge("partly") })).toBe("partly");
    expect(askVerdict({ right: true, judge: judge("wrong") })).toBe("wrong");
    // The judge gave nothing readable for this answer.
    expect(askVerdict({ right: true, judge: null })).toBe("not graded");
    // No judge ran: the exact check is all there is.
    expect(askVerdict({ right: true })).toBe("right");
    expect(askVerdict({ right: false })).toBe("wrong");
  });

  it("lists the key facts the judge did not find", () => {
    const facts = ["poke test", "maple glaze"];
    expect(judgeMissing(facts, { judge: { facts: [true, false] } })).toEqual([
      "maple glaze",
    ]);
    expect(judgeMissing(facts, { judge: null })).toBeNull();
    expect(judgeMissing(facts, {})).toBeNull();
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
