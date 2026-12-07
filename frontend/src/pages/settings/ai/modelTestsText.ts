import type {
  ModelTestDefaults,
  ModelTestEstimateLine,
  ModelTestRun,
  ModelTestSetting,
} from "../../../types";
import { formatUsdCost } from "../../../utils";

export const SETTINGS: ModelTestSetting[] = [
  "embedding",
  "background",
  "assistant",
];

/** Models a run may compare. */
export const MAX_MODELS = 4;

export const KIND_LABEL: Record<ModelTestRun["kind"], string> = {
  test_set: "Test set",
  embedding: "Embedding",
  background: "Background",
  assistant: "Assistant",
};

export const SETTING_TEXT: Record<ModelTestSetting, string> = {
  embedding:
    "Search on the test set: where the right video ranks for each search.",
  background:
    "Summaries, tags and chapters on the test set; the duplicate check and Recommended's searches on Horde's own set.",
  assistant:
    "Ask on the test set, graded by the judge; questions about Horde and categories on Horde's own set.",
};

/** What a setting's run starts from: the model in use, then the
 * recommended one when it differs. */
export function startingModels(
  defaults: ModelTestDefaults | undefined
): Record<ModelTestSetting, string[]> {
  const out = {} as Record<ModelTestSetting, string[]>;
  for (const setting of SETTINGS) {
    const found = defaults?.settings[setting];
    out[setting] = [
      ...new Set([found?.current ?? "", found?.recommended ?? ""]),
    ].filter(Boolean);
  }
  return out;
}

/** The models a setting's slots name: trimmed, blanks left out, and each
 * once (the same model picked twice is tested once). */
export function chosenModels(slots: string[]): string[] {
  return [...new Set(slots.map((m) => m.trim()).filter(Boolean))];
}

/** Whether the judge is one of the Assistant models tested, so it would
 * grade its own answers (left empty, the judge is ``fallback``). */
export function judgesItself(
  judge: string,
  fallback: string,
  tested: string[]
): boolean {
  return tested.includes(judge.trim() || fallback);
}

type Priced = Pick<ModelTestEstimateLine, "low_usd" | "high_usd" | "reason">;

/** "about $0.04, up to $0.07"; "free" when every model runs on the server;
 * "no price" with the reason when none is priced. */
export function costRange(lines: Priced[]): string {
  const priced = lines.filter((line) => line.low_usd != null);
  if (lines.length === 0) return "";
  if (priced.length === 0) return `no price: ${lines[0].reason ?? ""}`.trim();
  const low = priced.reduce((sum, line) => sum + (line.low_usd ?? 0), 0);
  const high = priced.reduce((sum, line) => sum + (line.high_usd ?? 0), 0);
  if (high === 0) return "free";
  const [lowText, highText] = [formatUsdCost(low), formatUsdCost(high)];
  const range =
    lowText === highText
      ? `about ${lowText}`
      : `about ${lowText}, up to ${highText}`;
  const unpriced = lines.length - priced.length;
  return unpriced ? `${range} (${unpriced} without a price)` : range;
}

/** What a run cost, beside what it was estimated to: no estimate means its
 *  provider publishes no prices, and then a cost of 0 is not known to be 0. */
export function runCost(
  run: Pick<ModelTestRun, "cost_usd" | "estimate_low_usd" | "estimate_high_usd">
): string {
  const spent = run.cost_usd > 0 ? formatUsdCost(run.cost_usd) : "";
  if (run.estimate_high_usd == null) {
    return spent ? `cost ${spent}` : "cost not reported by this provider";
  }
  if (run.estimate_high_usd === 0 && !spent) return "free";
  const estimated = costRange([
    {
      low_usd: run.estimate_low_usd ?? null,
      high_usd: run.estimate_high_usd,
      reason: null,
    },
  ]);
  return `cost ${spent || "$0"} (estimated ${estimated})`;
}

/** "summary 3/12" while a job runs. */
export function progressText(run: ModelTestRun): string {
  if (run.status !== "running") return "";
  const step = run.progress_step.replace(/_/g, " ");
  if (!run.progress_total) return step || "starting";
  return `${step} ${run.progress_done}/${run.progress_total}`.trim();
}

/** The host a test set's captions are sent to, for the warning. */
export function providerHost(baseUrl: string): string {
  try {
    return new URL(baseUrl).host || "your AI provider";
  } catch {
    return "your AI provider";
  }
}
