import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../../api";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { useConfirm } from "../../../context/ConfirmContext";
import { queryKeys } from "../../../queries/keys";
import type { MonitoringTokenCreated } from "../../../types";
import { formatRelative, parseApiDate } from "../../../utils";
import { PANEL_BTN } from "../constants";
import { useSettingsPage } from "../context";
import { Section } from "../ui";
import { withBase } from "../../../basePath";

/** Where the token is of use. */
const ADDRESSES = [
  {
    name: "Summary address",
    use: "Numbers for a dashboard",
    path: "/api/stats/summary",
  },
  {
    name: "Metrics address",
    use: "Metrics for Prometheus",
    path: "/api/metrics",
  },
];

/** The token just made or rotated: the only time it can be read. */
function NewToken({ token, onDone }: { token: string; onDone: () => void }) {
  const [copied, setCopied] = useState<"yes" | "failed" | null>(null);
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      // Plain-http pages have no clipboard API: the text is selectable.
      setCopied("failed");
    }
  };
  return (
    <div
      data-horde="monitoring-token-new"
      className="mb-3 rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-3"
    >
      <p className="mb-2 text-sm text-gray-300">
        Copy the token now. Horde keeps only a hash of it, so it is shown only
        this once.
      </p>
      <p
        aria-label="Monitoring token"
        className="mb-2 break-all rounded-lg border border-ink-700 bg-ink-950 p-2 font-mono text-sm text-gray-100 select-all"
      >
        {token}
      </p>
      <p className="mb-2 text-xs text-muted">
        Send it as the header{" "}
        <code className="font-mono">Authorization: Bearer {"<token>"}</code> to:
      </p>
      {ADDRESSES.map(({ name, use, path }) => {
        const url = window.location.origin + withBase(path);
        return (
          <div key={name} className="mb-3">
            <p className="mb-1 text-xs text-muted">{use}</p>
            <div className="flex items-center gap-2">
              <p
                aria-label={name}
                className="min-w-0 flex-1 break-all rounded-lg border border-ink-700 bg-ink-950 p-2 font-mono text-xs text-gray-100 select-all"
              >
                {url}
              </p>
              <button
                type="button"
                className={PANEL_BTN}
                aria-label={`Copy ${name.toLowerCase()}`}
                onClick={() => void copy(url)}
              >
                Copy
              </button>
            </div>
          </div>
        );
      })}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className={PANEL_BTN}
          onClick={() => void copy(token)}
        >
          Copy token
        </button>
        <button
          type="button"
          className={button("quiet", "sm")}
          onClick={onDone}
        >
          Done
        </button>
        <span role="status" className="text-xs text-muted">
          {copied === "yes"
            ? "Copied."
            : copied === "failed"
              ? "Could not copy. Select the text and copy it by hand."
              : ""}
        </span>
      </div>
    </div>
  );
}

/**
 * The read-only token dashboards (Homepage, Prometheus) send to read the stats
 * summary, the health snapshot and the metrics. Not an account: it opens
 * nothing else.
 */
export default function MonitoringSection({ wiki }: { wiki: boolean }) {
  const { match, showToast, showError } = useSettingsPage();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const status = useQuery({
    queryKey: queryKeys.system.monitoringToken,
    queryFn: ({ signal }) => api.getMonitoringToken({ signal }),
  });
  const [fresh, setFresh] = useState<MonitoringTokenCreated | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (
    action: () => Promise<MonitoringTokenCreated | void>,
    done: string
  ) => {
    setBusy(true);
    try {
      const result = await action();
      setFresh(result ?? null);
      showToast(done);
    } catch (err) {
      showError(`Could not change the monitoring token: ${describeError(err)}`);
    } finally {
      setBusy(false);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.system.monitoringToken,
      });
    }
  };

  const rotate = async () => {
    const ok = await confirm({
      title: "Rotate the monitoring token?",
      body: "The current token stops working at once. Dashboards need the new one.",
      confirmLabel: "Rotate",
    });
    if (ok)
      await run(() => api.rotateMonitoringToken(), "Monitoring token rotated");
  };

  const revoke = async () => {
    const ok = await confirm({
      title: "Revoke the monitoring token?",
      body: "Dashboards that use it can no longer read Horde's stats.",
      confirmLabel: "Revoke",
      danger: true,
    });
    if (ok)
      await run(() => api.revokeMonitoringToken(), "Monitoring token revoked");
  };

  const token = status.data;
  return (
    <Section
      anchor="monitoring"
      title="Monitoring"
      description="A read-only token for dashboards such as Homepage, and for Prometheus. It reads library and queue numbers, the health status and the metrics, and nothing else: no titles, media or settings."
      hidden={
        !match(
          "monitoring",
          "monitoring token",
          "token",
          "api token",
          "bearer",
          "prometheus",
          "metrics",
          "homepage",
          "grafana",
          "dashboard",
          "stats"
        )
      }
    >
      {fresh && <NewToken token={fresh.token} onDone={() => setFresh(null)} />}
      {token ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p
            className="text-sm text-gray-300"
            data-horde="monitoring-token-status"
          >
            {token.configured ? (
              <>
                <span className="font-mono text-gray-100">{token.hint}…</span>
                <span className="block text-xs text-muted">
                  Made{" "}
                  {token.created_at
                    ? parseApiDate(token.created_at).toLocaleDateString()
                    : ""}
                  {" · "}
                  {token.last_used_at
                    ? `last used ${formatRelative(token.last_used_at)}`
                    : "never used"}
                </span>
              </>
            ) : (
              "No token. Dashboards cannot read Horde without signing in."
            )}
          </p>
          <div className="flex flex-wrap gap-2">
            {token.configured ? (
              <>
                <button
                  type="button"
                  className={PANEL_BTN}
                  disabled={busy}
                  onClick={() => void rotate()}
                >
                  Rotate
                </button>
                <button
                  type="button"
                  className={button("danger", "sm")}
                  disabled={busy}
                  onClick={() => void revoke()}
                >
                  Revoke
                </button>
              </>
            ) : (
              <button
                type="button"
                className={PANEL_BTN}
                disabled={busy}
                onClick={() =>
                  void run(
                    () => api.createMonitoringToken(),
                    "Monitoring token created"
                  )
                }
              >
                Create token
              </button>
            )}
          </div>
        </div>
      ) : status.isError ? (
        <p className="text-sm text-muted">
          Could not load the monitoring token.
        </p>
      ) : (
        <p className="text-sm text-muted">Loading…</p>
      )}
      {wiki && (
        <p className="mt-3 text-xs text-muted">
          <a
            href={withBase("/wiki/ops/monitoring/")}
            target="_blank"
            rel="noreferrer"
            className="text-accent underline underline-offset-2"
          >
            Set up Homepage or Prometheus
          </a>
        </p>
      )}
    </Section>
  );
}
