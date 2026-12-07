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
