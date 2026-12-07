/** Reading a model test report: its jobs, each job's headline score, and
 * the items each job was scored on. The report is the engine's JSON, kept
 * as it was written, so every read here tolerates a missing field. */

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
    measure: "right answers, by the judge",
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
      // The judge reads meaning; the exact check needs each key fact in the
      // key's own words, so it marks right answers wrong. It stays beside.
      const exact = pct(path("answers", "right"));
      const judged = path("judged", "right");
      if (judged == null) {
        return {
          score: path("answers", "right"),
          extra: "exact wording; the judge graded none",
        };
      }
      const read = path("judged", "read");
      return {
        score: judged,
        extra:
          read != null && read < 1
            ? `the judge graded ${pct(read)} · exact wording ${exact}`
            : `exact wording ${exact}`,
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
