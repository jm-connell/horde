import { useEffect, useState, type ReactNode } from "react";
import { useSettingsPage } from "../context";
import { Section } from "../ui";
import { providerKindLabel } from "../aiProviderUsage";
import { STATUS_TIPS } from "../constants";
import {
  downloadErrorLabel,
  extractFailureCopy,
  retryCountdown,
} from "../../../downloadErrors";
import {
  formatRelative,
  formatSize,
  parseApiDate,
  safeHref,
} from "../../../utils";
import LoadingIndicator from "../../../components/LoadingIndicator";
import HelpTip from "../../../components/HelpTip";
import type { ExtractFailure } from "../../../types";
import type { SystemState } from "../useSystemState";
import RollingNumber from "../../../components/RollingNumber";

/**
 * The time, re-read every second while `until` is ahead (a retry countdown)
 * and every 30 seconds otherwise (how long ago a failure happened).
 */
function useNow(until: number): number {
  const [now, setNow] = useState(() => Date.now());
  const counting = until > now;
  useEffect(() => {
    // A retry time that arrives later starts from now, not from the mount.
    setNow(Date.now());
    const id = window.setInterval(
      () => setNow(Date.now()),
      counting ? 1000 : 30_000
    );
    return () => window.clearInterval(id);
  }, [counting]);
  return now;
}

function LastExtractFailure({ failure }: { failure: ExtractFailure }) {
  const copy = extractFailureCopy(failure);
  const href = safeHref(failure.url);
  const retryAt = failure.retry_at ?? null;
  const now = useNow(retryAt ? parseApiDate(retryAt).getTime() : Number.NaN);
  const countdown = retryAt ? retryCountdown(retryAt, now) : null;
  const ago = formatRelative(failure.at);
  const rateLimited = failure.kind === "rate_limit";
  return (
    <>
      <span className="text-danger">{downloadErrorLabel(failure.kind)}</span>
      {ago ? (
        <span className="text-xs text-muted tabular-nums"> · {ago}</span>
      ) : null}
      {copy.target ? (
        <div className="mt-0.5 text-xs text-gray-200">
          {href ? (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-accent underline underline-offset-2"
              // The row's HelpTip takes clicks to show its tip and would cancel this one.
              onClick={(e) => e.stopPropagation()}
            >
              {copy.target}
            </a>
          ) : (
            copy.target
          )}
        </div>
      ) : null}
      {copy.details ? (
        <div className="mt-0.5 text-xs text-gray-300">{copy.details}</div>
      ) : null}
      {/* A rate limit's canned "wait and retry" gives way to the countdown. */}
      {rateLimited ? null : (
        <div className="mt-0.5 text-xs text-muted">{copy.message}</div>
      )}
      {countdown ? (
        <div className="mt-0.5 text-xs text-muted tabular-nums">
          {countdown}
        </div>
      ) : null}
    </>
  );
}

function StatusRow({
  label,
  tip,
  children,
  ddClassName = "text-right text-gray-200",
}: {
  label: string;
  tip: string;
  children: ReactNode;
  ddClassName?: string;
}) {
  return (
    <HelpTip
      as="div"
      text={tip}
      placement="bottom"
      className="flex w-full cursor-help justify-between gap-4"
    >
      <dt className="text-gray-400">{label}</dt>
      <dd className={ddClassName}>{children}</dd>
    </HelpTip>
  );
}

export default function StatusSection({ system }: { system: SystemState }) {
  const { match } = useSettingsPage();
  const { storage, health, updateCheck } = system;

  return (
    <Section
      anchor="status"
      title="Status"
      hidden={
        !match(
          "health",
          "yt-dlp",
          "ollama",
          "disk",
          "review",
          "downloads",
          "gpu",
          "system status",
          "update",
          "version",
          "github",
          "git pull",
          "docker",
          "rebuild",
          "po token",
          "bot check",
          "cookies",
          "openrouter"
        )
      }
    >
      {health ? (
        <dl className="space-y-2 text-sm">
          <StatusRow
            label="Horde"
            tip={STATUS_TIPS.horde}
            ddClassName="text-right font-mono text-gray-200"
          >
            <span
              title={
                health.horde_sha ? `Commit ${health.horde_sha}` : undefined
              }
            >
              {health.horde_version ?? "unknown"}
            </span>
            {updateCheck && !updateCheck.error ? (
              <span className="ml-2 font-sans text-muted">
                {updateCheck.update_available
                  ? "· update available"
                  : health.horde_version && health.horde_version !== "unknown"
                    ? "· up to date"
                    : ""}
              </span>
            ) : null}
          </StatusRow>
          <StatusRow
            label="yt-dlp"
            tip={STATUS_TIPS.ytdlp}
            ddClassName="text-right font-mono text-gray-200"
          >
            {health.yt_dlp_version}
          </StatusRow>
          <StatusRow label="PO token provider" tip={STATUS_TIPS.pot}>
            {!health.pot_provider ? (
              "Not set up"
            ) : health.pot_provider.status === "ok" ? (
              <>
                Connected
                {health.pot_provider.version
                  ? ` (v${health.pot_provider.version})`
                  : ""}
              </>
            ) : (
              <span className="text-danger">
                {health.pot_provider.detail ?? "Unavailable"}
              </span>
            )}
          </StatusRow>
          {health.ai && (
            <StatusRow label="AI provider" tip={STATUS_TIPS.ai}>
              {!health.ai.enabled
                ? "Disabled"
                : !health.ai.configured
                  ? "Not set up"
                  : health.ai.reachable
                    ? `Connected${
                        providerKindLabel(health.ai.provider)
                          ? ` · ${providerKindLabel(health.ai.provider)}`
                          : ""
                      }`
                    : "Not reachable"}
              {health.ai.enabled &&
              health.ai.configured &&
              !health.ai.reachable &&
              health.ai.last_error ? (
                <div className="mt-0.5 max-w-xs text-xs text-danger">
                  {health.ai.last_error}
                </div>
              ) : null}
            </StatusRow>
          )}
          <StatusRow label="Cookies" tip={STATUS_TIPS.cookies}>
            {health.youtube?.cookies_configured
              ? "Configured"
              : "Not configured"}
          </StatusRow>
          <StatusRow label="Library" tip={STATUS_TIPS.library}>
            {storage
              ? `${storage.video_count} video${
                  storage.video_count === 1 ? "" : "s"
                } - ${formatSize(storage.total_bytes) || "0 B"}`
              : `${health.library_video_count} video${
                  health.library_video_count === 1 ? "" : "s"
                }`}
          </StatusRow>
          <StatusRow label="Pending import" tip={STATUS_TIPS.pendingImport}>
            <RollingNumber value={health.review_pending_count} />
          </StatusRow>
          <StatusRow label="Active downloads" tip={STATUS_TIPS.downloads}>
            <RollingNumber
              value={health.downloads?.active ?? health.active_downloads}
            />
            {health.downloads?.paused ? " · paused" : ""}
            {health.downloads?.held_reason ? (
              <span className="mt-0.5 block text-xs text-warning">
                {health.downloads.held_reason}
              </span>
            ) : null}
          </StatusRow>
          {health.workers && (
            <>
              <StatusRow label="AI queue" tip={STATUS_TIPS.aiQueue}>
                <RollingNumber value={health.workers.ai_queue_depth} />
                {health.workers.ai_running
                  ? ` · ${health.workers.ai_running} running`
                  : ""}
                {(health.workers.ai_error_count ?? 0) > 0
                  ? ` · ${health.workers.ai_error_count} failed`
                  : ""}
                {health.workers.ai_blocked_reason ? (
                  <span className="mt-0.5 block text-xs text-warning">
                    {health.workers.ai_blocked_reason}
                  </span>
                ) : null}
              </StatusRow>
              <StatusRow
                label="Video list queue"
                tip={STATUS_TIPS.catalogQueue}
              >
                <RollingNumber value={health.workers.catalog_queue_depth} />
                {health.workers.catalog_indexing ? " · listing" : ""}
              </StatusRow>
            </>
          )}
          {health.youtube?.last_extract_failure && (
            <StatusRow
              label="Last extract failure"
              tip={STATUS_TIPS.extractFailure}
              ddClassName="max-w-xs text-right text-gray-200"
            >
              <LastExtractFailure
                failure={health.youtube.last_extract_failure}
              />
            </StatusRow>
          )}
          {health.disk && (
            <StatusRow label="Disk free" tip={STATUS_TIPS.disk}>
              {formatSize(health.disk.free_bytes)} /{" "}
              {formatSize(health.disk.total_bytes)}
            </StatusRow>
          )}
        </dl>
      ) : (
        <LoadingIndicator label="Loading" className="py-4" />
      )}
    </Section>
  );
}
