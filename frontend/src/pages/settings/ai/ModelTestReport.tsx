import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../../../api";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { isActive, useModelTestReport } from "../../../queries/modelTests";
import { queryKeys } from "../../../queries/keys";
import type {
  ModelTestRun,
  ModelTestSetting,
  ReportQuestion,
  TestSetVideo,
} from "../../../types";
import { formatUsdCost } from "../../../utils";
import { useSettingsPage } from "../context";
import { Section } from "../ui";
import { useAiPage } from "./aiPageContext";
import {
  JOB_INFO,
  asRec,
  askVerdict,
  headline,
  jobsOf,
  judgeMissing,
  needsClip,
  num,
  pct,
  rankText,
  recordsOf,
  rowIds,
  type AskVerdict,
  type Job,
  type Rec,
} from "./modelTestReport";
import { KIND_LABEL, costRange, progressText } from "./modelTestsText";

/** The model setting each run tests, as Settings saves it. */
const SAVE_FIELD: Record<
  ModelTestSetting,
  "embed_model" | "chat_model" | "help_model"
> = {
  embedding: "embed_model",
  background: "chat_model",
  assistant: "help_model",
};

/** Item rows: the item, then one column per model (stacked under 640 px). */
const ROW_COLS: Record<number, string> = {
  1: "sm:grid-cols-[minmax(0,1fr)_8rem]",
  2: "sm:grid-cols-[minmax(0,1fr)_repeat(2,8rem)]",
  3: "sm:grid-cols-[minmax(0,1fr)_repeat(3,8rem)]",
  4: "sm:grid-cols-[minmax(0,1fr)_repeat(4,8rem)]",
};
const SIDE_COLS: Record<number, string> = {
  1: "sm:grid-cols-1",
  2: "sm:grid-cols-2",
  3: "sm:grid-cols-3",
  4: "sm:grid-cols-4",
};

type Tone = "good" | "warn" | "bad" | "plain";
const TONE: Record<Tone, string> = {
  good: "text-success",
  warn: "text-warning",
  bad: "text-danger",
  plain: "text-gray-200",
};
const VERDICT_TONE: Record<AskVerdict, Tone> = {
  right: "good",
  partly: "warn",
  wrong: "bad",
  "not graded": "plain",
};

interface Kept {
  videos: Map<string, TestSetVideo>;
  questions: Map<string, ReportQuestion>;
}

const str = (value: unknown): string =>
  typeof value === "string" ? value : "";
const strs = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v) => typeof v === "string") : [];
const short = (model: string): string => model.split("/").pop() || model;
const humanize = (id: string): string => id.replace(/[-_]+/g, " ");
const fractionTone = (value: number | null): Tone =>
  value === 1 ? "good" : value === 0 ? "bad" : "plain";

function clock(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** One run's report: a summary per model, then every item side by side. */
export default function ModelTestReport({
  runId,
  current,
  onBack,
}: {
  runId: number;
  /** Each setting's model now, so the one in use is marked. */
  current: Partial<Record<ModelTestSetting, string>>;
  onBack: () => void;
}) {
  const query = useModelTestReport(runId);
  const back = (
    <button
      type="button"
      className={`${button("quiet", "sm")} -ml-2`}
      onClick={onBack}
    >
      ← Model tests
    </button>
  );
  if (query.isPending) {
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-muted">Loading the report…</p>
      </div>
    );
  }
  if (query.isError) {
    const gone = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-danger">
          {gone
            ? "This run was deleted."
            : `Could not load the report: ${describeError(query.error)}`}
        </p>
      </div>
    );
  }
  const { run, report, items, questions } = query.data;
  const kept: Kept = {
    videos: new Map(items.map((v) => [v.id, v])),
    questions: new Map(questions.map((q) => [q.id, q])),
  };
  return (
    <div className="space-y-6">
      {back}
      <RunHeader run={run} report={report ?? null} />
      {report ? (
        <ReportBody
          run={run}
          report={report}
          kept={kept}
          current={run.kind === "test_set" ? undefined : current[run.kind]}
        />
      ) : (
        <p className="text-sm text-muted">
          {isActive(run)
            ? `The report appears here when the run is done. ${progressText(run)}`
            : run.status === "failed"
              ? "This run failed, so it has no report."
              : run.status === "cancelled"
                ? "This run was cancelled before it finished."
                : "This run's report is missing."}
        </p>
      )}
    </div>
  );
}

function RunHeader({ run, report }: { run: ModelTestRun; report: Rec | null }) {
  const testSet = asRec(report?.test_set);
  const writer = str(testSet?.writer_model);
  return (
    <div className="space-y-1">
      <h2 className="text-base font-semibold text-gray-100">
        {KIND_LABEL[run.kind]} run
      </h2>
      <p className="text-xs text-muted">
        {new Date(run.created_at).toLocaleString()} · cost{" "}
        <span className="text-gray-200">
          {formatUsdCost(run.cost_usd) || "$0"}
        </span>
        {run.estimate_high_usd != null &&
          ` (estimated ${costRange([
            {
              low_usd: run.estimate_low_usd ?? null,
              high_usd: run.estimate_high_usd,
              reason: null,
            },
          ])})`}
        {writer && ` · scored against the test set written by ${writer}`}
      </p>
      {run.judge_model && (
        <p className="text-xs text-muted">
          Ask graded by{" "}
          <span className="font-mono text-gray-300">{run.judge_model}</span>
        </p>
      )}
      {run.error && <p className="text-xs text-danger">{run.error}</p>}
    </div>
  );
}

function ReportBody({
  run,
  report,
  kept,
  current,
}: {
  run: ModelTestRun;
  report: Rec;
  kept: Kept;
  current: string | undefined;
}) {
  const results = asRec(report.results) ?? {};
  const models = strs(report.models).length ? strs(report.models) : run.models;
  const jobs = jobsOf(results);
  const resultOf = (model: string, job: Job): Rec | undefined =>
    asRec(asRec(results[model])?.[job]);
  return (
    <>
      <Summary
        run={run}
        report={report}
        models={models}
        jobs={jobs}
        resultOf={resultOf}
        current={current}
      />
      {jobs.map((job) => (
        <Section
          key={job}
          title={JOB_INFO[job].label}
          description={`${JOB_INFO[job].measure} · ${
            JOB_INFO[job].builtIn
              ? "on Horde's built-in test set"
              : "on your test set"
          }`}
        >
          {job === "categories" ? (
            <Categories
              models={models}
              results={models.map((m) => resultOf(m, job))}
            />
          ) : (
            <JobItems
              job={job}
              models={models}
              results={models.map((m) => resultOf(m, job))}
              kept={kept}
            />
          )}
        </Section>
      ))}
    </>
  );
}

function Summary({
  run,
  report,
  models,
  jobs,
  resultOf,
  current,
}: {
  run: ModelTestRun;
  report: Rec;
  models: string[];
  jobs: Job[];
  resultOf: (model: string, job: Job) => Rec | undefined;
  current: string | undefined;
}) {
  const setting = run.kind === "test_set" ? null : run.kind;
  const costs = asRec(report.cost_usd) ?? {};
  const seconds = asRec(report.seconds) ?? {};
  const costOf = (m: string) => formatUsdCost(num(costs[m])) || "$0";
  const timeOf = (m: string) => {
    const sec = num(seconds[m]);
    return sec != null ? `${Math.round(sec)} s` : "–";
  };
  /** The best score of a job, marked when models differ. */
  const bestOf = (job: Job): number | null => {
    const known = models
      .map((m) => headline(job, resultOf(m, job)).score)
      .filter((s): s is number => s != null);
    return models.length > 1 && known.length > 1 ? Math.max(...known) : null;
  };
  const isBest = (job: Job, m: string) => {
    const best = bestOf(job);
    return best != null && headline(job, resultOf(m, job)).score === best;
  };
  return (
    <>
      {/* Under 640 px, a card per model. */}
      <div className="space-y-3 sm:hidden">
        {models.map((m) => (
          <div
            key={m}
            className="ui-panel space-y-2 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
          >
            <p className="font-mono text-xs break-all text-gray-200">{m}</p>
            {jobs.map((job) => (
              <div key={job} className="flex items-start justify-between gap-3">
                <span className="text-sm text-gray-200">
                  {JOB_INFO[job].label}
                  <span className="block text-xs text-muted">
                    {JOB_INFO[job].measure}
                    {JOB_INFO[job].builtIn && " · built-in test set"}
                  </span>
                </span>
                <span className="text-right">
                  <ScoreCell
                    job={job}
                    result={resultOf(m, job)}
                    best={isBest(job, m)}
                  />
                </span>
              </div>
            ))}
            <p className="text-xs text-muted">
              Cost of this run{" "}
              <span className="text-gray-200">{costOf(m)}</span> · time{" "}
              <span className="text-gray-200">{timeOf(m)}</span>
            </p>
            {setting && (
              <UseModel setting={setting} model={m} inUse={m === current} />
            )}
          </div>
        ))}
      </div>
      <div className="hidden overflow-x-auto sm:block">
        <table className="w-full min-w-[28rem] text-left text-sm">
          <thead>
            <tr className="border-b border-ink-700 text-xs text-muted">
              <th scope="col" className="py-2 pr-3 font-medium">
                Score
              </th>
              {models.map((m) => (
                <th
                  key={m}
                  scope="col"
                  className="py-2 pr-3 font-mono font-medium break-all text-gray-200"
                >
                  {m}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-800">
            {jobs.map((job) => (
              <tr key={job}>
                <th scope="row" className="py-2 pr-3 align-top font-normal">
                  <span className="text-gray-200">{JOB_INFO[job].label}</span>
                  <span className="block text-xs text-muted">
                    {JOB_INFO[job].measure}
                    {JOB_INFO[job].builtIn && " · built-in test set"}
                  </span>
                </th>
                {models.map((m) => (
                  <td key={m} className="py-2 pr-3 align-top">
                    <ScoreCell
                      job={job}
                      result={resultOf(m, job)}
                      best={isBest(job, m)}
                    />
                  </td>
                ))}
              </tr>
            ))}
            <tr>
              <th scope="row" className="py-2 pr-3 font-normal text-gray-200">
                Cost of this run
              </th>
              {models.map((m) => (
                <td key={m} className="py-2 pr-3 text-gray-200">
                  {costOf(m)}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="py-2 pr-3 font-normal text-gray-200">
                Time
              </th>
              {models.map((m) => (
                <td key={m} className="py-2 pr-3 text-gray-200">
                  {timeOf(m)}
                </td>
              ))}
            </tr>
            {setting && (
              <tr>
                <td />
                {models.map((m) => (
                  <td key={m} className="py-2 pr-3">
                    <UseModel
                      setting={setting}
                      model={m}
                      inUse={m === current}
                    />
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

function ScoreCell({
  job,
  result,
  best,
}: {
  job: Job;
  result: Rec | undefined;
  best: boolean;
}) {
  const error = str(result?.error);
  if (error) {
    return (
      <span className="text-xs text-danger" title={error}>
        failed: {error}
      </span>
    );
  }
  if (!result) return <span className="text-muted">–</span>;
  const { score, extra } = headline(job, result);
  const usage = asRec(result.usage);
  const per1000 = num(usage?.usd_per_1000);
  const median = num(usage?.median_seconds);
  return (
    <div>
      <span
        className={`text-base font-semibold ${best ? "text-accent" : "text-gray-100"}`}
      >
        {pct(score)}
      </span>
      {extra && <span className="block text-xs text-muted">{extra}</span>}
      {(per1000 != null || median != null) && (
        <span className="block text-xs text-muted">
          {per1000 != null && `${formatUsdCost(per1000) || "$0"} per 1,000`}
          {per1000 != null && median != null && " · "}
          {median != null && `${median} s each`}
        </span>
      )}
    </div>
  );
}

function UseModel({
  setting,
  model,
  inUse,
}: {
  setting: ModelTestSetting;
  model: string;
  inUse: boolean;
}) {
  const { saveModels } = useAiPage();
  const { showError } = useSettingsPage();
  const client = useQueryClient();
  const [saving, setSaving] = useState(false);
  if (inUse) {
    return <span className="text-xs text-success">In use</span>;
  }
  return (
    <button
      type="button"
      className={button("secondary", "xs")}
      disabled={saving}
      aria-label={`Use ${model}`}
      onClick={async () => {
        setSaving(true);
        try {
          await saveModels({ [SAVE_FIELD[setting]]: model });
          await client.invalidateQueries({
            queryKey: queryKeys.modelTests.overview,
          });
        } catch (err) {
          showError(describeError(err));
        } finally {
          setSaving(false);
        }
      }}
    >
      Use this model
    </button>
  );
}

/** A job's items: a row each, opening to every model's output side by side. */
function JobItems({
  job,
  models,
  results,
  kept,
}: {
  job: Job;
  models: string[];
  results: (Rec | undefined)[];
  kept: Kept;
}) {
  const records = results.map((r) => recordsOf(job, r));
  const ids = rowIds(records);
  const failed = models
    .map((m, i) => [m, str(results[i]?.error)] as const)
    .filter(([, error]) => error);
  return (
    <div className="space-y-2">
      {failed.map(([m, error]) => (
        <p key={m} className="text-xs text-danger">
          <span className="font-mono">{m}</span> failed this job: {error}
        </p>
      ))}
      {ids.length === 0 ? (
        failed.length === 0 && (
          <p className="text-sm text-muted">No items were scored.</p>
        )
      ) : (
        <div className="ui-panel divide-y divide-ink-800 rounded-lg border border-ink-700 bg-ink-900">
          <div
            className={`hidden gap-3 px-4 py-2 text-xs text-muted sm:grid ${ROW_COLS[models.length]}`}
          >
            <span>Item</span>
            {models.map((m) => (
              <span key={m} className="truncate font-mono" title={m}>
                {short(m)}
              </span>
            ))}
          </div>
          {ids.map((id) => (
            <ItemRow
              key={id}
              job={job}
              id={id}
              models={models}
              records={records.map((r) => r[id])}
              kept={kept}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function ItemRow({
  job,
  id,
  models,
  records,
  kept,
}: {
  job: Job;
  id: string;
  models: string[];
  records: (Rec | undefined)[];
  kept: Kept;
}) {
  const [open, setOpen] = useState(false);
  const { label, sub } = itemLabel(job, id, kept);
  const key = itemKey(job, id, kept);
  return (
    <div data-testid="model-test-item">
      <button
        type="button"
        aria-expanded={open}
        className={`grid w-full grid-cols-1 gap-x-3 gap-y-1 px-4 py-2 text-left hover:bg-ink-800/60 ${ROW_COLS[models.length]}`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="min-w-0">
          <span className="block text-sm break-words text-gray-100">
            {label}
          </span>
          {sub && <span className="block text-xs text-muted">{sub}</span>}
        </span>
        {models.map((m, i) => {
          const { text, tone } = cell(job, records[i]);
          return (
            <span key={m} className={`text-sm ${TONE[tone]}`}>
              <span className="text-xs text-muted sm:hidden">{short(m)}: </span>
              {text}
            </span>
          );
        })}
      </button>
      {open && (
        <div className="space-y-3 px-4 pb-4">
          {key && (
            <div className="rounded-md bg-ink-800/60 px-3 py-2 text-xs text-gray-300">
              <span className="font-medium text-gray-200">Key: </span>
              {key}
            </div>
          )}
          <div
            className={`grid grid-cols-1 items-start gap-3 ${SIDE_COLS[models.length]}`}
          >
            {models.map((m, i) => (
              <div
                key={m}
                className="min-w-0 space-y-2 rounded-md border border-ink-700 px-3 py-2"
              >
                <p className="font-mono text-xs break-all text-muted">{m}</p>
                {records[i] ? (
                  <ItemDetail
                    job={job}
                    id={id}
                    rec={records[i] ?? {}}
                    kept={kept}
                  />
                ) : (
                  <p className="text-xs text-muted">Not run.</p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function itemLabel(
  job: Job,
  id: string,
  kept: Kept
): { label: string; sub: string } {
  if (job === "summary" || job === "tags" || job === "chapters") {
    const video = kept.videos.get(id);
    return { label: video?.title || id, sub: video?.channel ?? "" };
  }
  if (job === "search") {
    const search = [...kept.videos.values()]
      .flatMap((v) => v.searches)
      .find((s) => s.q === id);
    return {
      label: id,
      sub:
        search?.kind === "caption"
          ? "words from its captions"
          : search
            ? "describes the video"
            : "",
    };
  }
  if (job === "ask") {
    const question = kept.questions.get(id);
    return {
      label: question?.q || id,
      sub: question ? (kept.videos.get(question.video)?.title ?? "") : "",
    };
  }
  return { label: humanize(id), sub: "" };
}

function itemKey(job: Job, id: string, kept: Kept): ReactNode {
  if (job === "summary") {
    const facts = kept.videos.get(id)?.facts ?? [];
    return facts.length
      ? `says ${facts.map((group) => group.join(" or ")).join("; ")}`
      : null;
  }
  if (job === "tags") {
    const topics = kept.videos.get(id)?.topics ?? [];
    return topics.length
      ? `covers ${topics.map((group) => group.join(" or ")).join("; ")}`
      : null;
  }
  if (job === "chapters") {
    const parts = kept.videos.get(id)?.parts ?? [];
    return parts.length
      ? `new parts begin at ${parts
          .map((p) => `“${p.at}…” (${p.about.join(" or ")})`)
          .join("; ")}`
      : null;
  }
  if (job === "search") {
    const found = [...kept.videos.values()].filter((v) =>
      v.searches.some((s) => s.q === id)
    );
    return found.length
      ? `finds ${found.map((v) => v.title).join(" or ")}`
      : null;
  }
  if (job === "ask") {
    const question = kept.questions.get(id);
    if (!question) return null;
    return (
      <>
        {question.reference}
        {question.facts.length > 0 && (
          <span className="block text-muted">
            must say: {question.facts.join("; ")}
          </span>
        )}
      </>
    );
  }
  return null;
}

function cell(job: Job, rec: Rec | undefined): { text: string; tone: Tone } {
  if (!rec) return { text: "–", tone: "plain" };
  if (str(rec.error)) return { text: "failed", tone: "bad" };
  const fraction = (key: string) => {
    const value = num(rec[key]);
    return { text: pct(value), tone: fractionTone(value) };
  };
  const verdict = (right: unknown) =>
    right === true
      ? { text: "right", tone: "good" as Tone }
      : { text: "wrong", tone: "bad" as Tone };
  switch (job) {
    case "summary":
      return fraction("coverage");
    case "tags":
      return fraction("topics");
    case "chapters":
      return fraction("found");
    case "discovery":
      return fraction("on_topic");
    case "ask": {
      const said = askVerdict(rec);
      return { text: said, tone: VERDICT_TONE[said] };
    }
    case "duplicates":
    case "help":
      return verdict(rec.right);
    case "search": {
      const ranks = asRec(rec.hybrid)?.ranks;
      const first = Array.isArray(ranks) ? num(ranks[0]) : null;
      return {
        text: rankText(first),
        tone: first != null && first <= 3 ? "good" : "bad",
      };
    }
    case "categories":
      return { text: "", tone: "plain" };
  }
}

function ItemDetail({
  job,
  id,
  rec,
  kept,
}: {
  job: Job;
  id: string;
  rec: Rec;
  kept: Kept;
}) {
  const error = str(rec.error);
  const title = (id: string) => kept.videos.get(id)?.title || id;
  return (
    <div className="space-y-2 text-xs text-gray-300">
      {error && <p className="text-danger">Failed: {error}</p>}
      {job === "summary" && (
        <>
          <Output text={str(rec.text)} />
          <Missing items={strs(rec.missing)} />
          {strs(rec.avoid).length > 0 && (
            <p className="text-danger">
              Says what it should not: {strs(rec.avoid).join("; ")}
            </p>
          )}
          <p className="text-muted">
            {num(rec.words) ?? 0} words
            {rec.length_ok === false && " · too long or too short"}
            {rec.opening_ok === false && " · opens with filler"}
          </p>
        </>
      )}
      {job === "tags" && (
        <>
          <p className="break-words text-gray-200">
            {strs(rec.tags).join(", ") || "No tags."}
          </p>
          <p className="text-muted">
            {rec.count_ok === false && "Too many or too few tags. "}
            {rec.short === false && "Some tags are long."}
          </p>
        </>
      )}
      {job === "chapters" && (
        <>
          {Array.isArray(rec.chapters) && rec.chapters.length > 0 ? (
            <ul className="space-y-0.5">
              {rec.chapters.map((chapter, i) => {
                const [at, name] = Array.isArray(chapter) ? chapter : [];
                return (
                  <li key={i} className="break-words text-gray-200">
                    <span className="font-mono text-muted">
                      {clock(num(at) ?? 0)}
                    </span>{" "}
                    {str(name)}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-muted">No chapters made.</p>
          )}
          {rec.titles_ok === false && (
            <p className="text-muted">Some titles are too long or vague.</p>
          )}
        </>
      )}
      {job === "search" &&
        (["hybrid", "semantic", "keyword"] as const).map((mode) => {
          const found = asRec(rec[mode]);
          const ranks = Array.isArray(found?.ranks) ? found.ranks : [];
          return (
            <p key={mode} className="break-words">
              <span className="text-gray-200 capitalize">{mode}</span>:{" "}
              {ranks.map((r) => rankText(num(r))).join(", ") || "–"}
              {strs(found?.first).length > 0 && (
                <span className="block text-muted">
                  first: {strs(found?.first).map(title).join(" · ")}
                </span>
              )}
            </p>
          );
        })}
      {job === "duplicates" && (
        <p>
          Verdict:{" "}
          <span className="text-gray-200">
            {rec.verdict == null ? "none" : String(rec.verdict)}
          </span>
        </p>
      )}
      {job === "discovery" && (
        <>
          {str(rec.name) && (
            <p>
              Named: <span className="text-gray-200">{str(rec.name)}</span>
            </p>
          )}
          <ul className="list-inside list-disc text-gray-200">
            {strs(rec.queries).map((q, i) => (
              <li key={i} className="break-words">
                {q}
              </li>
            ))}
          </ul>
          {rec.no_channel === false && (
            <p className="text-muted">Names a channel in a search.</p>
          )}
        </>
      )}
      {(job === "ask" || job === "help") && (
        <>
          <Output text={str(rec.answer)} />
          {job === "ask" && rec.route_ok === false && (
            <p className="text-danger">
              Looked in the wrong place: {String(rec.routed ?? "nowhere")}
            </p>
          )}
          {job === "ask" && strs(rec.cited).length > 0 && (
            <p className="text-muted">
              Cited: {strs(rec.cited).map(title).join(" · ")}
            </p>
          )}
          {job === "help" && rec.linked === false && (
            <p className="text-muted">Did not link the setting.</p>
          )}
          {job === "ask" && <JudgeSays rec={rec} />}
          <Missing
            items={
              (job === "ask" &&
                judgeMissing(kept.questions.get(id)?.facts ?? [], rec)) ||
              strs(rec.missing)
            }
          />
        </>
      )}
      <Spent rec={rec} />
    </div>
  );
}

/** The judge's reading of an Ask answer, beside the answer itself. */
function JudgeSays({ rec }: { rec: Rec }) {
  if (!("judge" in rec)) return null;
  const said = askVerdict(rec);
  const unsupported = strs(asRec(rec.judge)?.unsupported);
  return (
    <>
      <p className={TONE[VERDICT_TONE[said]]}>
        {said === "not graded"
          ? "The judge could not grade this answer."
          : `The judge: ${said === "partly" ? "partly right" : said}.`}
      </p>
      {unsupported.length > 0 && (
        <p className="text-danger">
          Not in the videos: {unsupported.join("; ")}
        </p>
      )}
    </>
  );
}

function Missing({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return <p className="text-danger">Missing: {items.join("; ")}</p>;
}

function Spent({ rec }: { rec: Rec }) {
  const cost = num(rec.cost);
  const seconds = num(rec.seconds);
  if (cost == null && seconds == null) return null;
  return (
    <p className="text-muted">
      {cost != null && (formatUsdCost(cost) || "$0")}
      {cost != null && seconds != null && " · "}
      {seconds != null && `${seconds} s`}
    </p>
  );
}

/** Model output, as text only; long output is clipped behind "Show all". */
function Output({ text }: { text: string }) {
  const [all, setAll] = useState(false);
  if (!text) return <p className="text-muted">No reply.</p>;
  const long = needsClip(text);
  return (
    <div>
      <p
        className={`text-sm break-words whitespace-pre-wrap text-gray-200 ${
          long && !all ? "line-clamp-12" : ""
        }`}
      >
        {text}
      </p>
      {long && (
        <button
          type="button"
          className={`${button("quiet", "xs")} -ml-2`}
          onClick={() => setAll((a) => !a)}
        >
          {all ? "Show less" : "Show all"}
        </button>
      )}
    </div>
  );
}

/** Each model names its own categories, so they are listed per model. */
function Categories({
  models,
  results,
}: {
  models: string[];
  results: (Rec | undefined)[];
}) {
  return (
    <div
      className={`grid grid-cols-1 items-start gap-3 ${SIDE_COLS[models.length]}`}
    >
      {models.map((m, i) => {
        const found = asRec(results[i]?.categories) ?? {};
        const names = Object.keys(found);
        const error = str(results[i]?.error);
        return (
          <div
            key={m}
            className="min-w-0 space-y-1 rounded-md border border-ink-700 px-3 py-2 text-xs"
          >
            <p className="font-mono break-all text-muted">{m}</p>
            {error && <p className="text-danger">Failed: {error}</p>}
            {!error && names.length === 0 && (
              <p className="text-muted">No categories made.</p>
            )}
            <ul className="space-y-0.5 text-gray-200">
              {names.map((name) => (
                <li key={name} className="break-words">
                  {name}{" "}
                  <span className="text-muted">
                    ({strs(found[name]).length} videos)
                  </span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}
