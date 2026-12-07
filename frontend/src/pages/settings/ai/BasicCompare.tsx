import { useState } from "react";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import {
  isActive,
  useCancelModelTest,
  useModelTestEstimate,
  useModelTestReport,
  useStartModelTests,
} from "../../../queries/modelTests";
import type {
  ModelTestRun,
  ModelTestSetting,
  ModelTestsOverview,
  OpenRouterModel,
} from "../../../types";
import { PANEL_BTN } from "../constants";
import { Section } from "../ui";
import ModelField from "./ModelField";
import { ModelBadges, Verdict } from "./ModelVerdict";
import { modelsOf, overall } from "./modelTestReport";
import {
  KIND_LABEL,
  MAX_MODELS,
  SAMPLE_DEFAULT,
  SETTINGS,
  SETTING_TEXT,
  costRange,
  judgesItself,
  progressText,
  startingModels,
} from "./modelTestsText";

/** The Basic view of Compare models: pick models per setting, start, and
 *  read which to use. The writer, the sample and the judge are the
 *  defaults; Advanced changes them. */
export default function BasicCompare({
  overview,
  runs,
  chatModels,
  embedModels,
  host,
  offReason,
  onOpenRun,
  onToast,
  onError,
}: {
  overview: ModelTestsOverview;
  runs: ModelTestRun[];
  chatModels: OpenRouterModel[];
  embedModels: OpenRouterModel[];
  host: string;
  offReason: string | null;
  onOpenRun: (id: number) => void;
  onToast: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const { defaults } = overview;
  const [models, setModels] = useState(() => startingModels(defaults));
  const [adding, setAdding] = useState<ModelTestSetting | null>(null);
  const start = useStartModelTests();
  const cancel = useCancelModelTest();
  const active = runs.filter(isActive).reverse();
  // With no test set, Start writes one first, with the default writer.
  const write = overview.test_set
    ? null
    : { writer_model: defaults.writer, sample_size: SAMPLE_DEFAULT };
  const blocked =
    offReason ??
    (write && !defaults.writer ? "Pick a test writer in Advanced." : null);
  const picked = SETTINGS.filter((s) => models[s].length > 0).map(
    (setting) => ({ setting, models: models[setting] })
  );
  const body =
    blocked || picked.length === 0
      ? null
      : { write, runs: picked, judge_model: null };
  const estimate = useModelTestEstimate(body);
  const finished = SETTINGS.flatMap((setting) => {
    const run = runs.find(
      (r) =>
        r.kind === setting && (r.status === "done" || r.status === "failed")
    );
    return run ? [{ setting, run }] : [];
  });

  const run = async () => {
    if (!body) return;
    try {
      await start.mutateAsync(body);
      onToast(write ? "Writing a test set, then testing" : "Testing");
    } catch (err) {
      onError(describeError(err, "Could not start"));
    }
  };
  const stop = async () => {
    try {
      // Newest first, the running one last: the worker would start the
      // next queued job as soon as the running one stopped.
      for (const job of [...active].reverse()) await cancel.mutateAsync(job.id);
    } catch (err) {
      onError(describeError(err, "Could not cancel"));
    }
  };
  const add = (setting: ModelTestSetting, model: string) => {
    const name = model.trim();
    if (name && !models[setting].includes(name)) {
      setModels((m) => ({ ...m, [setting]: [...m[setting], name] }));
    }
    setAdding(null);
  };

  return (
    <>
      <Section
        anchor="ai-model-tests"
        first
        title="Models"
        description="Horde tests them on your own videos and says which to use."
      >
        <div className="max-w-3xl space-y-3">
          {SETTINGS.map((setting) => {
            const found = defaults.settings[setting];
            const title = KIND_LABEL[setting];
            return (
              <div
                key={setting}
                data-testid={`compare-${setting}`}
                className="ui-panel space-y-2 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
              >
                <div>
                  <h3 className="text-sm font-semibold text-gray-100">
                    {title}
                  </h3>
                  <p className="text-xs text-muted">{SETTING_TEXT[setting]}</p>
                </div>
                {setting === "assistant" &&
                  !defaults.settings.embedding.current && (
                    <p className="text-xs text-warning">
                      No embedding model is set: Ask and categories are skipped.
                    </p>
                  )}
                {setting === "assistant" &&
                  Boolean(defaults.settings.embedding.current) &&
                  judgesItself("", defaults.judge, models.assistant) && (
                    <p className="text-xs text-warning">
                      {defaults.judge} also grades the Ask answers, so it would
                      grade its own. Change the judge in Advanced.
                    </p>
                  )}
                <ul className="flex flex-wrap items-center gap-2">
                  {models[setting].map((model) => (
                    <li
                      key={model}
                      className="flex max-w-full min-w-0 items-center gap-1.5 rounded-full bg-ink-800 py-1 pr-1 pl-3"
                    >
                      <span
                        className="min-w-0 truncate font-mono text-xs text-gray-200"
                        title={model}
                      >
                        {model}
                      </span>
                      <ModelBadges
                        inUse={model === found.current}
                        recommended={model === found.recommended}
                      />
                      <button
                        type="button"
                        className="rounded-full px-1.5 text-sm text-muted hover:text-gray-100"
                        aria-label={`Remove ${model}`}
                        onClick={() =>
                          setModels((m) => ({
                            ...m,
                            [setting]: m[setting].filter((x) => x !== model),
                          }))
                        }
                      >
                        ×
                      </button>
                    </li>
                  ))}
                  {adding !== setting &&
                    models[setting].length < MAX_MODELS && (
                      <li>
                        <button
                          type="button"
                          className={PANEL_BTN}
                          onClick={() => setAdding(setting)}
                        >
                          + Add
                        </button>
                      </li>
                    )}
                </ul>
                {adding === setting && (
                  <div className="space-y-2">
                    <ModelField
                      label={`Add a ${title.toLowerCase()} model`}
                      tip="Horde's recommended models are listed first."
                      value=""
                      emptyOption="Pick a model…"
                      models={
                        setting === "embedding" ? embedModels : chatModels
                      }
                      pinRecommended
                      placeholder="A model id"
                      onSave={(model) => add(setting, model)}
                    />
                    <button
                      type="button"
                      className={button("quiet", "xs")}
                      // Not a blur first: the typed name would be added.
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => setAdding(null)}
                    >
                      Cancel
                    </button>
                  </div>
                )}
              </div>
            );
          })}
          {active.length > 0 ? (
            <div
              data-testid="compare-progress"
              className="ui-panel flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-accent/30 bg-ink-900 px-4 py-3"
            >
              <ul className="min-w-0 flex-1 basis-64 text-sm text-gray-200">
                {active.map((job) => (
                  <li key={job.id}>
                    {KIND_LABEL[job.kind]}
                    <span className="text-xs text-muted">
                      {" · "}
                      {progressText(job) || "waiting"}
                    </span>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className={PANEL_BTN}
                disabled={cancel.isPending}
                onClick={() => void stop()}
              >
                Cancel
              </button>
            </div>
          ) : (
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  className={button("primary", "sm")}
                  disabled={!body || start.isPending}
                  onClick={() => void run()}
                >
                  Start
                </button>
                {blocked ? (
                  <span className="text-xs text-warning">{blocked}</span>
                ) : (
                  estimate.data && (
                    <span className="text-xs text-muted">
                      Estimated cost:{" "}
                      <span className="text-gray-200">
                        {costRange(estimate.data.lines)}
                      </span>
                    </span>
                  )
                )}
              </div>
              {write && !blocked && (
                <p className="text-xs text-muted">
                  First writes a test set from {SAMPLE_DEFAULT} of your videos:
                  their captions go to {host}.
                </p>
              )}
            </div>
          )}
        </div>
      </Section>
      {finished.length > 0 && (
        <Section title="Results">
          <div className="max-w-3xl space-y-3">
            {finished.map(({ setting, run: job }) => (
              <Result
                key={job.id}
                setting={setting}
                run={job}
                current={defaults.settings[setting].current}
                onOpen={() => onOpenRun(job.id)}
              />
            ))}
          </div>
        </Section>
      )}
    </>
  );
}

/** A setting's latest finished test: the model to use, or why it failed. */
function Result({
  setting,
  run,
  current,
  onOpen,
}: {
  setting: ModelTestSetting;
  run: ModelTestRun;
  current: string | undefined;
  onOpen: () => void;
}) {
  const query = useModelTestReport(run.status === "done" ? run.id : null);
  const open = (
    <button
      type="button"
      className={`${button("quiet", "xs")} -ml-2`}
      onClick={onOpen}
    >
      Full report →
    </button>
  );
  if (run.status === "failed" || query.isError) {
    return (
      <div
        data-testid={`verdict-${setting}`}
        className="ui-panel space-y-1 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
      >
        <h3 className="text-sm font-semibold text-gray-100">
          {KIND_LABEL[setting]}: the test failed
        </h3>
        <p className="text-xs break-words text-danger">
          {run.error ??
            (query.isError ? describeError(query.error) : "No reason given.")}
        </p>
      </div>
    );
  }
  const report = query.data?.report;
  if (!report) {
    return <p className="text-sm text-muted">Loading…</p>;
  }
  return (
    <Verdict
      setting={setting}
      scores={overall(report, modelsOf(report, run.models))}
      current={current}
      named
      actions
    >
      {open}
    </Verdict>
  );
}
