/** Reading a model test report: its jobs, each job's headline score, the
 * items each job was scored on, and the model it recommends. The report is
 * the engine's JSON, kept as it was written, so every read here tolerates a
 * missing field. */

import { formatUsdCost } from "../../../utils";

export type Rec = Record<string, unknown>;

export type Job =
  | "search"
  | "summary"
  | "tags"
  | "chapters"
  | "duplicates"
  | "discovery"
  | "ask"
  | "help"
  | "categories";

export const JOB_INFO: Record<
  Job,
  { label: string; measure: string; builtIn: boolean; items: string }
> = {
  search: {
    label: "Search",
    measure: "right video in the top 3",
    builtIn: false,
    items: "queries",
  },
  summary: {
    label: "Summaries",
    measure: "facts covered",
    builtIn: false,
    items: "videos",
  },
  tags: {
    label: "Tags",
    measure: "subjects covered",
    builtIn: false,
    items: "videos",
  },
  chapters: {
    label: "Chapters",
    measure: "changes of subject found",
    builtIn: false,
    items: "videos",
  },
  duplicates: {
    label: "Duplicate check",
    measure: "right verdict",
    builtIn: true,
    items: "pairs",
  },
  discovery: {
    label: "Recommended's searches",
    measure: "searches on the subject",
    builtIn: true,
    items: "groups",
  },
  ask: {
    label: "Ask",
    measure: "right answers",
    builtIn: false,
    items: "questions",
  },
  help: {
    label: "Questions about Horde",
    measure: "right answers",
    builtIn: true,
    items: "questions",
  },
  categories: {
    label: "Categories",
    measure: "videos under a category",
    builtIn: true,
    items: "categories",
  },
};

const ORDER = Object.keys(JOB_INFO) as Job[];

export function asRec(value: unknown): Rec | undefined {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Rec)
    : undefined;
}

export function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function pct(value: number | null): string {
  return value == null ? "–" : `${Math.round(value * 100)}%`;
}

/** The jobs any model ran, in a fixed order. */
export function jobsOf(results: Record<string, unknown>): Job[] {
  const seen = new Set<string>();
  for (const jobs of Object.values(results)) {
    for (const job of Object.keys(asRec(jobs) ?? {})) seen.add(job);
  }
  return ORDER.filter((job) => seen.has(job));
}

/** The job's score (0 to 1) and, for search, the other ranks. */
export function headline(
  job: Job,
  result: Rec | undefined
): { score: number | null; extra: string } {
  const metrics = asRec(result?.metrics);
  if (!metrics) return { score: null, extra: "" };
  const path = (...keys: string[]) =>
    num(keys.reduce<unknown>((at, key) => asRec(at)?.[key], metrics));
  switch (job) {
    case "search": {
      const all = (k: string) => path("hybrid", "all", k);
      return {
        score: all("top3"),
        extra: `first ${pct(all("top1"))} · top 10 ${pct(all("top10"))}`,
      };
    }
    case "summary":
      return { score: path("coverage"), extra: "" };
    case "tags":
      return { score: path("topics"), extra: "" };
    case "chapters":
      return { score: path("found"), extra: "" };
    case "duplicates":
      return { score: path("right"), extra: "" };
    case "discovery":
      return { score: path("on_topic"), extra: "" };
    case "ask": {
      // The judge reads meaning. The exact check, which needs each key fact
      // in the key's own words, stands in only when the judge graded none.
      const judged = path("judged", "right");
      if (judged == null) {
        return {
          score: path("answers", "right"),
          extra: "judge graded none · exact match",
        };
      }
      const read = path("judged", "read");
      return {
        score: judged,
        extra: read != null && read < 1 ? `judge graded ${pct(read)}` : "",
      };
    }
    case "help":
      return { score: path("answers", "right"), extra: "" };
    case "categories":
      return { score: path("filed"), extra: "" };
  }
}

export type AskVerdict = "right" | "partly" | "wrong" | "not graded";

/** An Ask answer's verdict: the judge's when one ran (null: it gave nothing
 *  readable for this answer), else the exact check's. */
export function askVerdict(rec: Rec): AskVerdict {
  if (!("judge" in rec)) return rec.right === true ? "right" : "wrong";
  const verdict = asRec(rec.judge)?.verdict;
  return verdict === "right" || verdict === "partly" || verdict === "wrong"
    ? verdict
    : "not graded";
}

/** The key facts the judge did not find in an answer, in the key's order;
 *  null when the judge did not grade it. */
export function judgeMissing(facts: string[], rec: Rec): string[] | null {
  const found = asRec(rec.judge)?.facts;
  if (!Array.isArray(found)) return null;
  return facts.filter((_, i) => found[i] !== true);
}

/** The models a report tested, in its order; ``fallback`` (the run's) for
 *  a report that does not list them. */
export function modelsOf(report: Rec, fallback: string[]): string[] {
  const listed = Array.isArray(report.models)
    ? report.models.filter((m): m is string => typeof m === "string")
    : [];
  return listed.length ? listed : fallback;
}

/** A model's name without its provider ("openai/gpt-x" -> "gpt-x"). */
export function shortModel(model: string): string {
  return model.split("/").pop() || model;
}

export interface ModelScore {
  model: string;
  /** The mean of its job scores, 0 to 1; null when no job was scored. */
  score: number | null;
  /** What testing it cost, in USD; null when the report has no cost. */
  cost: number | null;
}

/** Each model's overall score: the mean of its job scores, a job it failed
 *  counted as 0. A job some model has no score for (it was skipped, or
 *  nothing graded it) is left out, so every model is scored on the same
 *  jobs. */
export function overall(report: Rec, models: string[]): ModelScore[] {
  const results = asRec(report.results) ?? {};
  const costs = asRec(report.cost_usd) ?? {};
  const scoreOf = (model: string, job: Job): number | null => {
    const result = asRec(asRec(results[model])?.[job]);
    if (typeof result?.error === "string" && result.error) return 0;
    return headline(job, result).score;
  };
  const jobs = jobsOf(results).filter((job) =>
    models.every((m) => scoreOf(m, job) != null)
  );
  return models.map((model) => {
    const scores = jobs.map((job) => scoreOf(model, job) ?? 0);
    return {
      model,
      score: scores.length
        ? scores.reduce((sum, s) => sum + s, 0) / scores.length
        : null,
      cost: num(costs[model]),
    };
  });
}

/** A cheaper model this far below the best score is still recommended. */
export const ABOUT_AS_GOOD = 0.05;
/** Costs this far apart are the same: a model priced alike costs a little
 *  more or less by its replies' length or the provider OpenRouter picked. */
export const SAME_COST = 0.1;
/** Scores and costs this close are equal (they are sums of floats). */
const SAME = 1e-9;

/** The model to use of those tested: the cheapest within ``ABOUT_AS_GOOD``
 *  of the best score (costs within ``SAME_COST`` of the cheapest count as
 *  the same, and then the better score wins; the best score when a cost is
 *  unknown), a tie going to the model in use. None when no model scored
 *  above 0. */
export function recommend(
  scores: ModelScore[],
  current: string | undefined
): { model: string; reason: string } | null {
  const scored = scores.filter(
    (s): s is ModelScore & { score: number } => s.score != null
  );
  const best = Math.max(0, ...scored.map((s) => s.score));
  if (best <= 0) return null;
  const near = scored.filter((s) => s.score >= best - ABOUT_AS_GOOD - SAME);
  const costs = near.map((s) => s.cost);
  const cheapest = costs.every((c) => c != null)
    ? Math.min(...(costs as number[]))
    : null;
  const tier =
    cheapest == null
      ? near
      : near.filter((s) => (s.cost ?? 0) <= cheapest * (1 + SAME_COST) + SAME);
  const pick = tier.reduce((kept, s) =>
    Math.abs(s.score - kept.score) > SAME
      ? s.score > kept.score
        ? s
        : kept
      : s.model === current
        ? s
        : kept
  );
  const others = scored.filter((s) => s.model !== pick.model);
  if (others.length === 0)
    return { model: pick.model, reason: "Only model tested." };
  const rival = others.reduce((kept, s) => (s.score > kept.score ? s : kept));
  if (pick.score >= rival.score - SAME) {
    return { model: pick.model, reason: "Best score." };
  }
  const compared =
    pct(pick.score) === pct(rival.score)
      ? `As good as ${shortModel(rival.model)} (${pct(pick.score)})`
      : `About as good as ${shortModel(rival.model)} ` +
        `(${pct(pick.score)} vs ${pct(rival.score)})`;
  return {
    model: pick.model,
    reason:
      `${compared}, for ${formatUsdCost(pick.cost) || "$0"} instead of ` +
      `${formatUsdCost(rival.cost) || "$0"}.`,
  };
}

/** A job's items for one model, by id. */
export function recordsOf(
  job: Job,
  result: Rec | undefined
): Record<string, Rec> {
  const found = asRec(result?.[JOB_INFO[job].items]) ?? {};
  const out: Record<string, Rec> = {};
  for (const [id, value] of Object.entries(found)) {
    out[id] = asRec(value) ?? {};
  }
  return out;
}

/** Every model's item ids, in the order first seen. */
export function rowIds(records: (Record<string, Rec> | undefined)[]): string[] {
  const ids: string[] = [];
  const seen = new Set<string>();
  for (const found of records) {
    for (const id of Object.keys(found ?? {})) {
      if (!seen.has(id)) {
        seen.add(id);
        ids.push(id);
      }
    }
  }
  return ids;
}

/** "1st", "22nd"; "not found" when the right video was not returned. */
export function rankText(rank: number | null | undefined): string {
  if (rank == null) return "not found";
  const tens = rank % 100;
  const suffix =
    tens >= 11 && tens <= 13
      ? "th"
      : (({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[rank % 10] ??
        "th");
  return `${rank}${suffix}`;
}

/** Output longer than twelve lines is clipped behind "Show all". */
export function needsClip(text: string): boolean {
  return text.split("\n").length > 12 || text.length > 900;
}
