import { useEffect, useState } from "react";
import { getItem, setItem } from "../../../storage";
import { useSearchParams } from "react-router-dom";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { useConfirm } from "../../../context/ConfirmContext";
import {
  isActive,
  useCancelModelTest,
  useDeleteModelTest,
  useModelTestEstimate,
  useModelTests,
  useStartModelTests,
  useWriteTestSet,
} from "../../../queries/modelTests";
import { useAiModels } from "../../../queries/status";
import type {
  EstimateRequest,
  ModelTestDefaults,
  ModelTestEstimate,
  ModelTestRun,
  ModelTestSetting,
  OpenRouterModel,
  TestSetSummary,
} from "../../../types";
import { formatUsdCost } from "../../../utils";
import { INPUT_COMPACT, PANEL_BTN } from "../constants";
import { useSettingsPage } from "../context";
import { Section, Toggle } from "../ui";
import BasicCompare from "./BasicCompare";
import ModelField from "./ModelField";
import ModelTestReport from "./ModelTestReport";
import { ModelBadges } from "./ModelVerdict";
import ReindexPrompt from "./ReindexPrompt";
import TestSetView from "./TestSetView";
import { useAiPage } from "./aiPageContext";
import {
  KIND_LABEL,
  MAX_MODELS,
  SAMPLE_DEFAULT,
  SETTINGS,
  SETTING_TEXT,
  chosenModels,
  costRange,
  judgesItself,
  progressText,
  runCost,
  providerHost,
  startingModels,
} from "./modelTestsText";

const SAMPLE_MIN = 10;
const SAMPLE_MAX = 100;
/** Where the browser remembers Basic or Advanced. */
const VIEW_KEY = "horde.compareModelsView";

const STATUS_PILL: Record<ModelTestRun["status"], string> = {
  queued: "bg-ink-800 text-muted ring-ink-700",
  running: "bg-accent/15 text-accent ring-accent/30",
  done: "bg-success/15 text-success ring-success/30",
  failed: "bg-danger/15 text-danger ring-danger/30",
  cancelled: "bg-ink-800 text-muted ring-ink-700",
};

/** Settings → AI → Compare models. Basic: models per setting, Start, and
 *  the model to use. Advanced: the test set, a run per setting with its
 *  judge, and every run. */
export default function TestsPane() {
  const [params, setParams] = useSearchParams();
  const [advanced, setAdvanced] = useState(
    () => getItem(VIEW_KEY) === "advanced"
  );
  const runId = Number(params.get("run")) || null;
  const view = params.get("view");
  // A report or the test set opens at the top of the page.
  useEffect(() => {
    if (runId !== null || view) window.scrollTo({ top: 0 });
  }, [runId, view]);
  const { showToast, showError } = useSettingsPage();
  const { aiDraft, aiStatus } = useAiPage();
  const tests = useModelTests();
  const overview = tests.overview;
  const chatModels = useAiModels("chat", aiDraft.base_url).data?.models ?? [];
  const embedUrl = aiDraft.embed_base_url || aiDraft.base_url;
  const embedList = useAiModels("embed", embedUrl).data;
  const embedModels = embedList?.embedding_models?.length
    ? embedList.embedding_models
    : (embedList?.models ?? []);
  const aiOff = !aiDraft.enabled || aiStatus?.configured === false;
  const offReason = aiOff ? "Turn on AI in Providers first." : null;

  const back = () =>
    setParams((p) => {
      p.delete("run");
      p.delete("view");
      return p;
    });
  if (runId !== null) {
    const settings = overview?.defaults.settings;
    return (
      <div className="space-y-4">
        <ReindexPrompt />
        <ModelTestReport
          runId={runId}
          current={{
            embedding: settings?.embedding?.current,
            background: settings?.background?.current,
            assistant: settings?.assistant?.current,
          }}
          onBack={back}
        />
      </div>
    );
  }
  if (view === "test-set") return <TestSetView onBack={back} />;
  if (tests.isPending) {
    return <p className="text-sm text-muted">Loading…</p>;
  }
  if (tests.isError || !overview) {
    return (
      <p className="text-sm text-danger">
        Could not load: {describeError(tests.error)}
      </p>
    );
  }
  const switchView = (
    <label className="flex max-w-3xl items-center justify-end gap-2 text-sm text-gray-200">
      Advanced
      <Toggle
        checked={advanced}
        onChange={() => {
          setAdvanced(!advanced);
          setItem(VIEW_KEY, advanced ? "basic" : "advanced");
        }}
      />
    </label>
  );
  if (!advanced) {
    return (
      <>
        {switchView}
        <ReindexPrompt />
        <BasicCompare
          key={JSON.stringify(overview.defaults)}
          overview={overview}
          runs={tests.runs}
          chatModels={chatModels}
          embedModels={embedModels}
          host={providerHost(aiDraft.base_url)}
          offReason={offReason}
          onOpenRun={(id) =>
            setParams((p) => {
              p.set("run", String(id));
              return p;
            })
          }
          onToast={showToast}
          onError={showError}
        />
      </>
    );
  }
  return (
    <>
      {switchView}
      <TestSetSection
        summary={overview.test_set ?? null}
        writer={overview.defaults.writer}
        models={chatModels}
        host={providerHost(aiDraft.base_url)}
        offReason={offReason}
        onToast={showToast}
        onError={showError}
      />
      <RunSection
        key={JSON.stringify(overview.defaults)}
        defaults={overview.defaults}
        hasTestSet={Boolean(overview.test_set)}
        chatModels={chatModels}
        embedModels={embedModels}
        offReason={offReason}
        onToast={showToast}
        onError={showError}
      />
      <RunsSection
        runs={tests.runs}
        hasMore={tests.hasNextPage}
        loadingMore={tests.isFetchingNextPage}
        onMore={() => void tests.fetchNextPage()}
        onError={showError}
      />
    </>
  );
}

function TestSetSection({
  summary,
  writer: defaultWriter,
  models,
  host,
  offReason,
  onToast,
  onError,
}: {
  summary: TestSetSummary | null;
  writer: string;
  models: OpenRouterModel[];
  host: string;
  offReason: string | null;
  onToast: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [, setParams] = useSearchParams();
  const [open, setOpen] = useState(false);
  const [writer, setWriter] = useState(defaultWriter);
  const [sample, setSample] = useState(SAMPLE_DEFAULT);
  const write = useWriteTestSet();
  const showForm = open || !summary;
  const body: EstimateRequest | null =
    showForm && writer && !offReason
      ? { write: { writer_model: writer, sample_size: sample }, runs: [] }
      : null;
  const estimate = useModelTestEstimate(body);

  const submit = async () => {
    try {
      await write.mutateAsync({ writer_model: writer, sample_size: sample });
      onToast("Writing the test set. The current one stays until it is done.");
      setOpen(false);
    } catch (err) {
      onError(describeError(err, "Could not write the test set"));
    }
  };

  return (
    <Section
      anchor="ai-model-tests"
      first
      title="Test set"
      description="What each feature should find in a sample of your videos, written once by a strong model."
    >
      <div className="max-w-3xl space-y-4">
        {summary ? (
          <div className="ui-panel flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3">
            <p className="min-w-0 flex-1 basis-64 text-sm text-gray-200">
              {summary.videos} videos · written{" "}
              {new Date(summary.written_at).toLocaleDateString()} by{" "}
              <span className="font-mono text-xs">{summary.writer_model}</span>
              <span className="text-muted">
                {" "}
                {summary.cost_usd > 0 && `· ${formatUsdCost(summary.cost_usd)}`}
                {summary.dropped
                  ? ` · ${summary.dropped} ${summary.dropped === 1 ? "key" : "keys"} dropped`
                  : ""}
              </span>
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() =>
                  setParams((p) => {
                    p.set("tab", "ai");
                    p.set("pane", "tests");
                    p.set("view", "test-set");
                    p.delete("run");
                    return p;
                  })
                }
              >
                View
              </button>
              <button
                type="button"
                className={PANEL_BTN}
                aria-expanded={open}
                onClick={() => setOpen((o) => !o)}
              >
                Regenerate
              </button>
            </div>
          </div>
        ) : (
          <p className="text-sm text-muted">No test set yet.</p>
        )}
        {showForm && (
          <div className="space-y-3">
            <ModelField
              label="Test writer"
              tip="Writes the test set once. Tests never use it."
              value={writer}
              models={models}
              placeholder="e.g. openai/gpt-6.1-terra"
              onSave={setWriter}
            />
            <label className="flex items-center gap-3 text-sm text-gray-200">
              Videos to sample
              <input
                type="number"
                min={SAMPLE_MIN}
                max={SAMPLE_MAX}
                value={sample}
                onChange={(e) => setSample(Number(e.target.value) || 0)}
                onBlur={() =>
                  setSample((n) =>
                    Math.min(SAMPLE_MAX, Math.max(SAMPLE_MIN, Math.round(n)))
                  )
                }
                className={INPUT_COMPACT}
              />
            </label>
            <p className="text-xs text-muted">
              Sends the captions of up to {sample} videos to {host}.
              {estimate.data ? (
                <>
                  {" "}
                  Estimated cost:{" "}
                  <span className="text-gray-200">
                    {costRange(estimate.data.lines)}
                  </span>
                </>
              ) : null}
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                className={button("primary", "sm")}
                disabled={
                  Boolean(offReason) ||
                  !writer ||
                  write.isPending ||
                  sample < SAMPLE_MIN ||
                  sample > SAMPLE_MAX
                }
                onClick={() => void submit()}
              >
                {summary ? "Write a new test set" : "Write a test set"}
              </button>
              {offReason && (
                <span className="text-xs text-warning">{offReason}</span>
              )}
            </div>
          </div>
        )}
      </div>
    </Section>
  );
}

function RunSection({
  defaults,
  hasTestSet,
  chatModels,
  embedModels,
  offReason,
  onToast,
  onError,
}: {
  defaults: ModelTestDefaults;
  hasTestSet: boolean;
  chatModels: OpenRouterModel[];
  embedModels: OpenRouterModel[];
  offReason: string | null;
  onToast: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [models, setModels] = useState(() => startingModels(defaults));
  const [judge, setJudge] = useState(defaults.judge);
  const [details, setDetails] = useState(false);
  const start = useStartModelTests();
  const blocked = offReason ?? (hasTestSet ? null : "Write a test set first.");
  const chosen = (setting: ModelTestSetting) => chosenModels(models[setting]);
  const runs = SETTINGS.filter((s) => chosen(s).length > 0).map((setting) => ({
    setting,
    models: chosen(setting),
  }));
  const estimate = useModelTestEstimate(
    blocked || runs.length === 0 ? null : { runs, judge_model: judge || null }
  );

  const queue = async (settings: ModelTestSetting[]) => {
    const picked = runs.filter((run) => settings.includes(run.setting));
    if (picked.length === 0) return;
    try {
      await start.mutateAsync({ runs: picked, judge_model: judge || null });
      onToast(
        picked.length === 1
          ? `${KIND_LABEL[picked[0].setting]} test queued`
          : `${picked.length} tests queued`
      );
    } catch (err) {
      onError(describeError(err, "Could not start the test"));
    }
  };

  const setSlot = (setting: ModelTestSetting, index: number, value: string) =>
    setModels((m) => ({
      ...m,
      [setting]: m[setting].map((v, i) => (i === index ? value : v)),
    }));

  return (
    <Section
      anchor="ai-model-test-runs"
      title="Models"
      description="Up to four per setting."
    >
      <div className="max-w-3xl space-y-4">
        {SETTINGS.map((setting) => {
          const title = KIND_LABEL[setting];
          const list = setting === "embedding" ? embedModels : chatModels;
          const lines = estimate.data?.lines.filter(
            (line) => line.setting === setting
          );
          return (
            <div
              key={setting}
              data-testid={`model-test-${setting}`}
              className="ui-panel space-y-3 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="text-sm font-semibold text-gray-100">{title}</h3>
                {lines && lines.length > 0 && (
                  <span className="text-xs text-muted">{costRange(lines)}</span>
                )}
              </div>
              <p className="text-xs text-muted">{SETTING_TEXT[setting]}</p>
              {setting === "assistant" &&
                !defaults.settings.embedding.current && (
                  <p className="text-xs text-warning">
                    No embedding model is set: Ask and categories are skipped.
                  </p>
                )}
              {models[setting].map((value, index) => (
                <div key={index} className="relative max-w-xl">
                  <ModelField
                    label={`${title} model ${index + 1}`}
                    tip="Up to four per setting."
                    badges={
                      value && (
                        <ModelBadges
                          inUse={value === defaults.settings[setting].current}
                          recommended={
                            value === defaults.settings[setting].recommended
                          }
                        />
                      )
                    }
                    value={value}
                    models={list}
                    pinRecommended
                    placeholder="A model id"
                    onSave={(v) => setSlot(setting, index, v)}
                  />
                  <button
                    type="button"
                    className={`${button("quiet", "xs")} absolute -top-1 right-0`}
                    aria-label={`Remove ${title} model ${index + 1}`}
                    onClick={() =>
                      setModels((m) => ({
                        ...m,
                        [setting]: m[setting].filter((_, i) => i !== index),
                      }))
                    }
                  >
                    Remove
                  </button>
                </div>
              ))}
              {setting === "assistant" && (
                <ModelField
                  label="Judge"
                  tip="Grades the Ask answers."
                  value={judge}
                  models={chatModels}
                  placeholder="e.g. openai/gpt-6-luna"
                  onSave={setJudge}
                />
              )}
              {setting === "assistant" &&
                Boolean(defaults.settings.embedding.current) &&
                judgesItself(judge, defaults.judge, chosen(setting)) && (
                  <p className="text-xs text-warning">
                    The judge is also tested here, so it grades its own answers.
                  </p>
                )}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={PANEL_BTN}
                  disabled={models[setting].length >= MAX_MODELS}
                  onClick={() =>
                    setModels((m) => ({ ...m, [setting]: [...m[setting], ""] }))
                  }
                >
                  Add model
                </button>
                <button
                  type="button"
                  className={PANEL_BTN}
                  disabled={
                    Boolean(blocked) ||
                    chosen(setting).length === 0 ||
                    start.isPending
                  }
                  onClick={() => void queue([setting])}
                >
                  Run {title.toLowerCase()} test
                </button>
              </div>
            </div>
          );
        })}
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className={button("primary", "sm")}
            disabled={Boolean(blocked) || runs.length === 0 || start.isPending}
            onClick={() => void queue(SETTINGS)}
          >
            Run all
          </button>
          {blocked ? (
            <span className="text-xs text-warning">{blocked}</span>
          ) : (
            estimate.data && (
              <EstimateLine
                estimate={estimate.data}
                open={details}
                onToggle={() => setDetails((d) => !d)}
              />
            )
          )}
        </div>
        {details && estimate.data && !blocked && (
          <EstimateDetails estimate={estimate.data} />
        )}
      </div>
    </Section>
  );
}

function EstimateLine({
  estimate,
  open,
  onToggle,
}: {
  estimate: ModelTestEstimate;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <span className="text-xs text-muted">
      Estimated cost:{" "}
      <span className="text-gray-200">{costRange(estimate.lines)}</span>{" "}
      <button
        type="button"
        className={button("quiet", "xs")}
        aria-expanded={open}
        onClick={onToggle}
      >
        {open ? "Hide details" : "Details"}
      </button>
    </span>
  );
}

function EstimateDetails({ estimate }: { estimate: ModelTestEstimate }) {
  return (
    <table className="w-full max-w-3xl text-left text-xs">
      <thead className="text-muted">
        <tr>
          <th className="py-1 pr-3 font-medium">Setting</th>
          <th className="py-1 pr-3 font-medium">Model</th>
          <th className="py-1 font-medium">Estimate</th>
        </tr>
      </thead>
      <tbody>
        {estimate.lines.map((line, i) => (
          <tr key={i} className="border-t border-ink-700">
            <td className="py-1 pr-3 text-gray-300">
              {KIND_LABEL[line.setting]}
              {line.role === "judge" ? " (judge)" : ""}
            </td>
            <td className="py-1 pr-3 font-mono text-gray-200">{line.model}</td>
            <td className="py-1 text-gray-300">{costRange([line])}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RunsSection({
  runs,
  hasMore,
  loadingMore,
  onMore,
  onError,
}: {
  runs: ModelTestRun[];
  hasMore: boolean;
  loadingMore: boolean;
  onMore: () => void;
  onError: (msg: string) => void;
}) {
  const [, setParams] = useSearchParams();
  const confirm = useConfirm();
  const cancel = useCancelModelTest();
  const remove = useDeleteModelTest();

  const open = (run: ModelTestRun) =>
    setParams((p) => {
      p.set("tab", "ai");
      p.set("pane", "tests");
      if (run.kind === "test_set") {
        p.set("view", "test-set");
        p.delete("run");
      } else {
        p.set("run", String(run.id));
        p.delete("view");
      }
      return p;
    });

  const onDelete = async (run: ModelTestRun) => {
    const ok = await confirm({
      title: `Delete this ${KIND_LABEL[run.kind].toLowerCase()} ${run.kind === "test_set" ? "job" : "report"}?`,
      body: "The test set stays.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    try {
      await remove.mutateAsync(run.id);
    } catch (err) {
      onError(describeError(err, "Could not delete the test"));
    }
  };

  return (
    <Section title="Runs">
      {runs.length === 0 ? (
        <p className="text-sm text-muted">No runs yet.</p>
      ) : (
        <ul className="max-w-3xl divide-y divide-ink-700 rounded-lg border border-ink-700">
          {runs.map((run) => (
            <li
              key={run.id}
              data-testid="model-test-run"
              className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3"
            >
              <div className="min-w-0 flex-1 basis-64 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-gray-100">
                    {KIND_LABEL[run.kind]}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${STATUS_PILL[run.status]}`}
                  >
                    {run.status}
                  </span>
                  <span className="text-xs text-muted">
                    {progressText(run)}
                  </span>
                </div>
                <p className="truncate font-mono text-xs text-gray-300">
                  {run.models.join(", ")}
                </p>
                <p className="text-xs text-muted">
                  {new Date(run.created_at).toLocaleString()} · {runCost(run)}
                </p>
                {run.error && (
                  <p className="text-xs break-words text-danger">{run.error}</p>
                )}
              </div>
              <div className="flex gap-2">
                {(run.status === "done" || run.kind !== "test_set") && (
                  <button
                    type="button"
                    className={PANEL_BTN}
                    onClick={() => open(run)}
                  >
                    Open
                  </button>
                )}
                {isActive(run) ? (
                  <button
                    type="button"
                    className={PANEL_BTN}
                    disabled={cancel.isPending}
                    onClick={() =>
                      cancel
                        .mutateAsync(run.id)
                        .catch((err) =>
                          onError(describeError(err, "Could not cancel"))
                        )
                    }
                  >
                    Cancel
                  </button>
                ) : (
                  <button
                    type="button"
                    className={button("danger", "sm")}
                    onClick={() => void onDelete(run)}
                  >
                    Delete
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {hasMore && (
        <button
          type="button"
          className={`${PANEL_BTN} mt-3`}
          disabled={loadingMore}
          onClick={onMore}
        >
          Show more
        </button>
      )}
    </Section>
  );
}
