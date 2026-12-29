import { api } from "../../../api";
import { describeError } from "../../../apiErrors";
import ThemedSelect from "../../../components/ThemedSelect";
import Collapse from "../../../components/Collapse";
import type { AiSchedule } from "../../../types";
import AiQueueStatus from "../AiQueueStatus";
import { useSettingsPage } from "../context";
import { useAiPage } from "./aiPageContext";
import { ProcessActionRow, Section } from "../ui";
import { AI_SCHEDULE_OPTIONS, INPUT_COMPACT, PANEL_BTN } from "../constants";

export default function JobsPane() {
  const { q, match, showToast, showError } = useSettingsPage();
  const {
    aiDraft,
    setAiDraft,
    saveAi,
    aiStatus,
    systemStats,
    openRouterCosts,
    aiProcessingAction,
    runAiProcess,
    catchUpScope,
    setCatchUpScope,
    individualStepsOpen,
    setIndividualStepsOpen,
    reindexPrompt,
    setReindexPrompt,
    refreshAiStatus,
  } = useAiPage();
  const stepsOpen = individualStepsOpen || Boolean(q);

  return (
    <>
      <Section
        anchor="ai-queue"
        first
        title="Queue"
        description="Live AI job status and pause/resume."
        hidden={
          !match(
            "queue",
            "idle",
            "embedded",
            "pause",
            "resume",
            "process",
            "gpu jobs",
            "embed missing"
          )
        }
      >
        {aiStatus ? (
          <AiQueueStatus
            aiStatus={aiStatus}
            systemStats={systemStats}
            openRouterCosts={openRouterCosts}
            onPause={async () => {
              try {
                await api.pauseAi();
              } catch (err) {
                showError(`Could not pause AI queue: ${describeError(err)}`);
                return;
              }
              await saveAi({ paused: true });
              showToast("AI queue paused");
            }}
            onResume={async () => {
              try {
                await api.resumeAi();
              } catch (err) {
                showError(`Could not resume AI queue: ${describeError(err)}`);
                return;
              }
              await saveAi({ paused: false });
              showToast("AI queue resumed");
            }}
            onIndexMissing={() => runAiProcess("embeds")}
            indexBusy={aiProcessingAction === "embeds"}
          />
        ) : (
          <p className="text-sm text-muted">Loading…</p>
        )}
        {aiStatus?.paused && (
          <p className="mt-2 text-xs text-warning">
            Queue is paused — jobs won’t run until you resume.
          </p>
        )}
        {!aiStatus?.paused &&
          (aiStatus?.waiting_count ?? 0) > 0 &&
          aiStatus?.blocked_reason && (
            <p className="mt-2 text-xs text-warning">
              Jobs are waiting — {aiStatus.blocked_reason}
            </p>
          )}
        {(aiStatus?.error_count ?? 0) > 0 && (
          <div className="ui-panel mt-3 space-y-2 rounded-lg border border-ink-700 bg-ink-950 px-3 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-medium text-gray-300">
                Failed jobs ({aiStatus?.error_count})
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={PANEL_BTN}
                  onClick={async () => {
                    const res = await api.retryFailedAiJobs().catch((err) => {
                      showError(`Could not retry jobs: ${describeError(err)}`);
                      return null;
                    });
                    if (res) {
                      showToast(
                        `Retried ${res.retried} job${res.retried === 1 ? "" : "s"}`
                      );
                      refreshAiStatus();
                    }
                  }}
                >
                  Retry all
                </button>
                <button
                  type="button"
                  className={PANEL_BTN}
                  onClick={async () => {
                    const res = await api.clearFailedAiJobs(0).catch((err) => {
                      showError(`Could not clear jobs: ${describeError(err)}`);
                      return null;
                    });
                    if (res) {
                      showToast(
                        `Cleared ${res.deleted} failed job${res.deleted === 1 ? "" : "s"}`
                      );
                      refreshAiStatus();
                    }
                  }}
                >
                  Clear failed
                </button>
              </div>
            </div>
            <ul className="space-y-2">
              {(aiStatus?.recent_failures ?? []).slice(0, 8).map((job) => (
                <li
                  key={job.id ?? `${job.kind}-${job.updated_at}`}
                  className="flex items-start justify-between gap-3 text-xs"
                >
                  <div className="min-w-0">
                    <p className="truncate text-gray-200">
                      {job.title || job.kind.replace(/_/g, " ")}
                    </p>
                    <p className="truncate text-muted">
                      {job.kind.replace(/_/g, " ")}
                      {job.attempts > 0 ? ` · ${job.attempts} attempts` : ""}
                    </p>
                    {job.error && (
                      <p className="mt-0.5 truncate text-danger">{job.error}</p>
                    )}
                  </div>
                  {job.id != null && (
                    <button
                      type="button"
                      className="shrink-0 text-accent hover:underline"
                      onClick={async () => {
                        try {
                          await api.retryAiJob(job.id!);
                          showToast("Job requeued");
                        } catch (err) {
                          showError(
                            `Could not requeue job: ${describeError(err)}`
                          );
                        }
                        refreshAiStatus();
                      }}
                    >
                      Retry
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        {reindexPrompt && (
          <div className="ui-panel mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
            <p>{reindexPrompt}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() => {
                  setReindexPrompt(null);
                  void runAiProcess("reindex_embeds");
                }}
              >
                Re-embed
              </button>
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() => setReindexPrompt(null)}
              >
                Not now
              </button>
            </div>
          </div>
        )}
      </Section>

      <Section
        anchor="ai-automatic"
        title="Automatic"
        description="When Horde queues AI work on its own. Important for large libraries."
        hidden={
          !match(
            "when to run",
            "schedule",
            "timer",
            "set time",
            "on download",
            "on request",
            "automatic"
          )
        }
      >
        <div className="max-w-md space-y-3">
          <ThemedSelect
            aria-label="AI schedule"
            value={aiDraft.schedule}
            options={AI_SCHEDULE_OPTIONS.map((o) => ({
              value: o.value,
              label: o.label,
            }))}
            onChange={(value) => saveAi({ schedule: value as AiSchedule })}
            className="w-full max-w-sm"
            buttonClassName="w-full"
          />
          <p className="text-xs text-muted">
            {
              AI_SCHEDULE_OPTIONS.find((o) => o.value === aiDraft.schedule)
                ?.description
            }
          </p>
          {aiDraft.schedule === "timer" && (
            <label className="block">
              <span className="mb-1 block text-xs text-muted">
                Timer interval (hours)
              </span>
              <input
                type="number"
                min={0.25}
                max={168}
                step={0.25}
                value={aiDraft.timer_hours}
                onChange={(e) =>
                  setAiDraft((d) => ({
                    ...d,
                    timer_hours: Number(e.target.value) || 6,
                  }))
                }
                onBlur={(e) =>
                  saveAi({
                    timer_hours: Number(e.target.value) || 6,
                  })
                }
                className={INPUT_COMPACT}
              />
            </label>
          )}
          {aiDraft.schedule === "set_time" && (
            <label className="block">
              <span className="mb-1 block text-xs text-muted">
                Daily run time (local)
              </span>
              <input
                type="time"
                value={aiDraft.schedule_time || "03:00"}
                onChange={(e) =>
                  setAiDraft((d) => ({
                    ...d,
                    schedule_time: e.target.value || "03:00",
                  }))
                }
                onBlur={(e) =>
                  saveAi({
                    schedule_time: e.target.value || "03:00",
                  })
                }
                className={INPUT_COMPACT}
              />
            </label>
          )}
        </div>
      </Section>

      <Section
        anchor="ai-run-now"
        title="Run now"
        description="Queue embedding, tagging, and category jobs on demand."
        hidden={
          !match(
            "process",
            "run all",
            "individual steps",
            "whole library",
            "reindex",
            "recent",
            "full",
            "embeds",
            "embeddings",
            "rebuild",
            "re-embed",
            "tags",
            "categories",
            "catch up",
            "run now"
          )
        }
      >
        <div className="space-y-3">
          <div>
            <p className="mb-2 text-sm font-medium text-gray-200">Catch up</p>
            <p className="mb-3 text-xs text-muted">
              Queue missing embeddings and AI tags, then refresh categories.
            </p>
            <div className="ui-panel mb-3 flex max-w-md rounded-lg border border-ink-700 bg-ink-900 p-0.5">
              <button
                type="button"
                aria-pressed={catchUpScope === "all_recent"}
                onClick={() => setCatchUpScope("all_recent")}
                className={
                  catchUpScope === "all_recent"
                    ? "flex-1 rounded-md bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent"
                    : "flex-1 rounded-md px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200"
                }
              >
                Recent (30 days)
              </button>
              <button
                type="button"
                aria-pressed={catchUpScope === "all_full"}
                onClick={() => setCatchUpScope("all_full")}
                className={
                  catchUpScope === "all_full"
                    ? "flex-1 rounded-md bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent"
                    : "flex-1 rounded-md px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200"
                }
              >
                Whole library
                <span className="ml-1.5 rounded-full border border-warning/40 bg-warning/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-warning">
                  Heavy
                </span>
              </button>
            </div>
            <button
              type="button"
              disabled={!!aiProcessingAction || !!aiStatus?.paused}
              onClick={() => runAiProcess(catchUpScope)}
              className={PANEL_BTN}
            >
              {aiProcessingAction === catchUpScope
                ? "Queuing…"
                : "Run catch-up"}
            </button>
          </div>

          <div className="border-t border-ink-800 pt-3">
            <button
              type="button"
              onClick={() => setIndividualStepsOpen((o) => !o)}
              aria-expanded={stepsOpen}
              className="mb-2 inline-flex items-center gap-1 text-xs font-medium uppercase tracking-wider text-muted hover:text-gray-300"
            >
              <svg
                viewBox="0 0 24 24"
                className={`h-3 w-3 shrink-0 transition-transform duration-200 ease-fluid ${
                  stepsOpen ? "" : "-rotate-90"
                }`}
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d="m6 9 6 6 6-6" />
              </svg>
              {stepsOpen ? "Hide individual steps" : "Show individual steps"}
            </button>
            <Collapse open={stepsOpen}>
              <div className="space-y-4">
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">
                    Embeddings
                  </p>
                  <div className="divide-y divide-ink-800">
                    <ProcessActionRow
                      label="Embed missing videos"
                      description="Compute embeddings for videos that have none, are stale, or were embedded with a different embedding model."
                      busy={aiProcessingAction === "embeds"}
                      disabled={!!aiProcessingAction || !!aiStatus?.paused}
                      onClick={() => runAiProcess("embeds")}
                    />
                    <ProcessActionRow
                      label="Re-embed everything"
                      description="Queue every video for embedding again (even if already queued) and refresh categories when done. Use this after changing the embedding model."
                      heavy
                      busy={aiProcessingAction === "reindex_embeds"}
                      disabled={!!aiProcessingAction || !!aiStatus?.paused}
                      onClick={() => runAiProcess("reindex_embeds")}
                    />
                  </div>
                </div>
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">
                    Tags
                  </p>
                  <div className="divide-y divide-ink-800">
                    <ProcessActionRow
                      label="Tag untagged videos"
                      description="Ask the background model to suggest tags only for videos that do not have AI tags yet."
                      busy={aiProcessingAction === "missing_tags"}
                      disabled={!!aiProcessingAction || !!aiStatus?.paused}
                      onClick={() => runAiProcess("missing_tags")}
                    />
                    <ProcessActionRow
                      label="Re-tag everything"
                      description="Re-run AI tag enrichment for every unlocked video. Heavier than tagging untagged videos only."
                      heavy
                      busy={aiProcessingAction === "full_tags"}
                      disabled={!!aiProcessingAction || !!aiStatus?.paused}
                      onClick={() => runAiProcess("full_tags")}
                    />
                  </div>
                </div>
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">
                    Categories
                  </p>
                  <div className="divide-y divide-ink-800">
                    <ProcessActionRow
                      label="Refresh categories"
                      description="Invent browse categories from a diverse sample, then rematch shelves using embeddings. Run after re-embedding if you changed the embedding model."
                      busy={aiProcessingAction === "categories"}
                      disabled={!!aiProcessingAction || !!aiStatus?.paused}
                      onClick={() => runAiProcess("categories")}
                    />
                  </div>
                </div>
              </div>
            </Collapse>
          </div>
        </div>
      </Section>
    </>
  );
}
