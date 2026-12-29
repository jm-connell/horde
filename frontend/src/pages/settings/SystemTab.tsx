import { Link } from "react-router-dom";
import { describeError } from "../../apiErrors";
import { useSettingsPage } from "./context";
import { useAiCore } from "./ai/useAiCore";
import BackupSection from "./system/BackupSection";
import ResetHordePanel from "./system/ResetHordePanel";
import StatusSection from "./system/StatusSection";
import StorageSection from "./system/StorageSection";
import UpdatesSection from "./system/UpdatesSection";
import { useSystemState } from "./useSystemState";
import { Section } from "./ui";
import { PANEL_BTN } from "./constants";
import { api } from "../../api";
import { useConfirm } from "../../context/ConfirmContext";
import AiQueueStatus from "./AiQueueStatus";
import BackgroundActivity from "./BackgroundActivity";
import NotificationsSection from "./NotificationsSection";
import SecuritySection from "./system/SecuritySection";
import MonitoringSection from "./system/MonitoringSection";
import SystemStatsSnippet from "./SystemStatsSnippet";
import RollingNumber from "../../components/RollingNumber";
import { withBase } from "../../basePath";

export default function SystemTab() {
  const confirm = useConfirm();
  const system = useSystemState();
  const ai = useAiCore();
  const { match, showToast, showError } = useSettingsPage();
  const {
    storage,
    health,
    catalogStatus,
    catalogIndexing,
    setCatalogIndexing,
    refreshCatalogStatus,
    systemActivity,
    metadataSyncStatus,
  } = system;
  const {
    aiStatus,
    systemStats,
    openRouterCosts,
    saveAi,
    runAiProcess,
    aiProcessingAction,
    appSettings,
  } = ai;

  return (
    <>
      <UpdatesSection system={system} />

      <StorageSection storage={storage} />

      <BackupSection />

      <Section
        anchor="resources"
        title="Resources"
        hidden={
          !match(
            "resources",
            "memory",
            "none detected",
            "passthrough",
            "cpu",
            "ram",
            "gpu",
            "vram",
            "temperature",
            "nvidia",
            "amd",
            "intel",
            "rocm",
            "system"
          )
        }
      >
        <p className="mb-3 max-w-2xl text-xs text-muted">
          CPU, RAM, and GPU as seen from this Horde process. AI workload sizing
          uses the Ollama machine instead (see AI → Providers).
        </p>
        <SystemStatsSnippet stats={systemStats} />
      </Section>

      <StatusSection system={system} />

      <Section
        anchor="server-log"
        title="Server log"
        description="Everything Horde logs, with its debug detail and how long each request took, kept across restarts. Read and follow it here instead of docker logs."
        action={
          <Link to="/logs" className={PANEL_BTN}>
            Open server log
          </Link>
        }
        hidden={
          !match(
            "server log",
            "logs",
            "log",
            "debug",
            "errors",
            "warnings",
            "requests",
            "troubleshooting",
            "docker logs"
          )
        }
      />

      <Section
        anchor="background-activity"
        title="Background activity"
        description="Live and recent jobs — ffmpeg, downloads, AI, channel video lists, folder scans — with why each started. Refresh video lists picks up new channels and checks ready ones for new uploads; Full relist re-walks every channel."
        hidden={
          !match(
            "background tasks",
            "background activity",
            "ffmpeg",
            "sprites",
            "seek previews",
            "thumbnails",
            "cpu usage",
            "scanner",
            "loudness",
            "normalization",
            "yt-dlp",
            "activity",
            "channel catalog",
            "video list",
            "queue",
            "ai process",
            "metadata sync",
            "refresh catalogs",
            "refresh video lists",
            "full relist",
            "gpu jobs",
            "embed missing"
          )
        }
      >
        <div className="space-y-4">
          <div className="rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-3">
            <BackgroundActivity activity={systemActivity} />
          </div>

          {(appSettings?.channel_catalog_enabled ?? true) && (
            <div className="rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium uppercase tracking-wide text-muted">
                  Channel video lists
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={catalogIndexing}
                    onClick={async () => {
                      if (catalogIndexing) return;
                      setCatalogIndexing(true);
                      try {
                        const result = await api.indexChannelCatalog({
                          mode: "incremental",
                        });
                        showToast(
                          result.detail || "Channel video lists refreshed"
                        );
                        refreshCatalogStatus();
                      } catch (err) {
                        showToast(
                          err instanceof Error && err.message
                            ? err.message
                            : "Could not refresh channel video lists"
                        );
                      } finally {
                        setCatalogIndexing(false);
                      }
                    }}
                    className={PANEL_BTN + " px-2.5! py-1! text-xs!"}
                  >
                    {catalogIndexing ? "Working…" : "Refresh video lists"}
                  </button>
                  <button
                    type="button"
                    disabled={catalogIndexing}
                    onClick={async () => {
                      if (catalogIndexing) return;
                      const ok = await confirm({
                        title: "List every channel again?",
                        body: "Re-walk every channel’s upload list up to the max-videos cap. This can take a long time on large libraries.",
                        confirmLabel: "Relist",
                      });
                      if (!ok) return;
                      setCatalogIndexing(true);
                      try {
                        const result = await api.indexChannelCatalog({
                          mode: "full",
                        });
                        showToast(
                          result.detail || "Full channel relist queued"
                        );
                        refreshCatalogStatus();
                      } catch (err) {
                        showToast(
                          err instanceof Error && err.message
                            ? err.message
                            : "Could not start the full relist"
                        );
                      } finally {
                        setCatalogIndexing(false);
                      }
                    }}
                    className={
                      PANEL_BTN +
                      " px-2.5! py-1! text-xs! border-ink-600! text-muted!"
                    }
                  >
                    Full relist…
                  </button>
                </div>
              </div>
              {catalogStatus ? (
                <dl className="space-y-1.5 text-sm">
                  <div className="flex justify-between gap-3">
                    <dt className="text-gray-400">Queue</dt>
                    <dd className="text-gray-200">
                      <RollingNumber value={catalogStatus.queue_depth} />{" "}
                      pending
                      {catalogStatus.running ? " · running" : ""}
                    </dd>
                  </div>
                  {(catalogStatus.current_channel ||
                    catalogStatus.current_channel_url) && (
                    <div className="flex justify-between gap-3">
                      <dt className="text-gray-400">Current</dt>
                      <dd className="truncate text-right text-gray-200">
                        {catalogStatus.current_channel ||
                          catalogStatus.current_channel_url}
                      </dd>
                    </div>
                  )}
                  {catalogStatus.current_phase && (
                    <div className="flex justify-between gap-3">
                      <dt className="text-gray-400">Phase</dt>
                      <dd className="text-gray-200">
                        {catalogStatus.current_phase}
                        {catalogStatus.total > 0
                          ? ` · ${catalogStatus.done}/${catalogStatus.total}`
                          : ""}
                      </dd>
                    </div>
                  )}
                  {catalogStatus.catalogs
                    .filter((c) => c.last_error)
                    .slice(0, 2)
                    .map((c) => (
                      <p
                        key={c.id ?? c.channel_url}
                        className="text-xs text-danger"
                      >
                        {c.channel_name || c.channel_url}: {c.last_error}
                      </p>
                    ))}
                  {!catalogStatus.running &&
                    catalogStatus.queue_depth === 0 && (
                      <p className="text-xs text-muted">
                        Idle
                        {catalogStatus.catalogs.filter(
                          (c) => c.status === "ready"
                        ).length
                          ? ` · ${
                              catalogStatus.catalogs.filter(
                                (c) => c.status === "ready"
                              ).length
                            } channel video list(s) ready`
                          : ""}
                      </p>
                    )}
                </dl>
              ) : (
                <p className="text-sm text-muted">Loading…</p>
              )}
            </div>
          )}

          {aiStatus && (
            <div className="rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium uppercase tracking-wide text-muted">
                  AI
                </p>
              </div>
              <AiQueueStatus
                aiStatus={aiStatus}
                systemStats={systemStats}
                openRouterCosts={openRouterCosts}
                compact
                onPause={async () => {
                  try {
                    await api.pauseAi();
                  } catch (err) {
                    showError(
                      `Could not pause AI queue: ${describeError(err)}`
                    );
                    return;
                  }
                  await saveAi({ paused: true });
                  showToast("AI queue paused");
                }}
                onResume={async () => {
                  try {
                    await api.resumeAi();
                  } catch (err) {
                    showError(
                      `Could not resume AI queue: ${describeError(err)}`
                    );
                    return;
                  }
                  await saveAi({ paused: false });
                  showToast("AI queue resumed");
                }}
                onIndexMissing={() => runAiProcess("embeds")}
                indexBusy={aiProcessingAction === "embeds"}
              />
            </div>
          )}

          {metadataSyncStatus?.running && (
            <div className="rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-3">
              <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">
                Metadata sync
              </p>
              <p className="text-sm text-gray-300">
                {metadataSyncStatus.done + metadataSyncStatus.failed}/
                {metadataSyncStatus.total}
                {metadataSyncStatus.current_title
                  ? ` — ${metadataSyncStatus.current_title}`
                  : ""}
              </p>
              {metadataSyncStatus.last_error && (
                <p className="mt-1 text-xs text-danger">
                  {metadataSyncStatus.last_error}
                </p>
              )}
            </div>
          )}
        </div>
      </Section>

      <SecuritySection wiki={!!health?.wiki_available} />

      <MonitoringSection wiki={!!health?.wiki_available} />

      <NotificationsSection />

      {health?.wiki_available ? (
        <Section
          title="Documentation"
          hidden={
            !match(
              "documentation",
              "docs",
              "wiki",
              "manual",
              "help",
              "guide",
              "api",
              "swagger"
            )
          }
        >
          <p className="mb-3 text-xs text-muted">
            Product wiki and interactive API reference for Horde.
          </p>
          <div className="flex flex-wrap gap-3">
            <a
              href={withBase("/wiki/")}
              target="_blank"
              rel="noreferrer"
              className={PANEL_BTN}
            >
              Wiki
            </a>
            <a
              href={withBase("/docs")}
              target="_blank"
              rel="noreferrer"
              className={PANEL_BTN}
            >
              API (Swagger)
            </a>
          </div>
        </Section>
      ) : null}

      <Section
        anchor="reset"
        title="Reset Horde"
        hidden={
          !match(
            "reset",
            "factory",
            "wipe",
            "erase",
            "restore defaults",
            "setup wizard"
          )
        }
      >
        <ResetHordePanel storage={storage} health={health} />
      </Section>
    </>
  );
}
