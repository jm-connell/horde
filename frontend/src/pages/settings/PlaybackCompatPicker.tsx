import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { queryKeys } from "../../queries/keys";
import { useCompatSummary } from "../../queries/status";
import type {
  CompatCopyResolution,
  DownloadVideoCodec,
} from "../../hooks/useSettings";
import type { SystemStats } from "../../types";
import { formatSize } from "../../utils";
import { probeDecodeSupport } from "../../utils/decodeCapability";
import { CHIP, CHIP_ACTIVE, PANEL_BTN } from "./constants";
import { withBase } from "../../basePath";

type Level = "low" | "mid" | "high";

type ModeInfo = {
  id: DownloadVideoCodec;
  title: string;
  badge?: string;
  summary: string;
  storage: { level: Level; label: string };
  compute: { level: Level; label: string };
  /** Conversion is part of normal operation → warn loudly without a GPU. */
  needsGpu: "required" | "partial" | "none";
};

const MODES: ModeInfo[] = [
  {
    id: "av1",
    title: "AV1 only",
    badge: "Recommended if your devices support it",
    summary:
      "YouTube’s own files, up to 4K HDR. Won’t play on older iPhones, many TVs, or in Safari on M1/M2 iPads and Macs.",
    storage: { level: "low", label: "Smallest" },
    compute: { level: "low", label: "None" },
    needsGpu: "none",
  },
  {
    id: "h264_native",
    title: "H.264 only, up to 1080p",
    summary: "Plays everywhere.",
    storage: { level: "mid", label: "~1.5–2× AV1" },
    compute: { level: "low", label: "None" },
    needsGpu: "none",
  },
  {
    id: "h264_convert",
    title: "H.264 only, full resolution",
    summary: "Converts 1440p/4K on this server and replaces the original.",
    storage: { level: "high", label: "~2–3× AV1 at 4K" },
    compute: { level: "high", label: "Heavy — GPU strongly advised" },
    needsGpu: "required",
  },
  {
    id: "sidecar",
    title: "AV1 + H.264 copy",
    badge: "Most compatible",
    summary:
      "The AV1 original, and a copy up to 1080p for devices that can’t play it.",
    storage: { level: "high", label: "Significantly more: +50–150%" },
    compute: { level: "mid", label: "Low for new downloads" },
    needsGpu: "partial",
  },
];

const LEVEL_CLASS: Record<Level, string> = {
  low: "border-success/30 bg-success/10 text-success",
  mid: "border-ink-600 bg-ink-800 text-gray-300",
  high: "border-warning/30 bg-warning/10 text-warning",
};

function Pill({
  level,
  label,
  kind,
}: {
  level: Level;
  label: string;
  kind: string;
}) {
  return (
    <span
      className={`rounded-full border px-2 py-0.5 text-[11px] ${LEVEL_CLASS[level]}`}
    >
      {kind}: <span className="font-medium">{label}</span>
    </span>
  );
}

function hardwareSummary(stats: SystemStats | null | undefined): {
  hasGpuEncode: boolean;
  gpuName: string | null;
  encoderLabel: string;
  gpuVisibleButUnusable: boolean;
} {
  const enc = stats?.encode ?? null;
  const gpuName = enc?.gpu_name ?? stats?.gpu?.name ?? null;
  const hasGpuEncode = Boolean(enc?.hw_h264);
  const encoder = enc?.encoder_h264;
  const encoderLabel = encoder
    ? `${encoder} (${hasGpuEncode ? "GPU" : "CPU"})`
    : "No H.264 encoder found in ffmpeg";
  return {
    hasGpuEncode,
    gpuName,
    encoderLabel,
    gpuVisibleButUnusable: Boolean(gpuName && !enc?.ffmpeg_has_hw_encoder),
  };
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

function cpuLabel(stats: SystemStats | null | undefined): string {
  const model = stats?.cpu_model?.trim();
  const cores = stats?.cpu_count;
  if (model && cores) return `${model}, ${cores} threads`;
  return model || (cores ? `${cores} CPU threads` : "the CPU");
}

/** Sidecar mode with full-resolution copies: 1440p/4K are encoded here. */
const SIDECAR_FULL_RES: Pick<
  ModeInfo,
  "summary" | "storage" | "compute" | "needsGpu"
> = {
  summary:
    "The AV1 original, and a copy up to 4K for devices that can’t play it.",
  storage: { level: "high", label: "Much more: +100–200% at 4K" },
  compute: {
    level: "high",
    label: "Heavy for 1440p/4K — GPU strongly advised",
  },
  needsGpu: "required",
};

export default function PlaybackCompatPicker({
  mode,
  onChange,
  copyResolution,
  onCopyResolutionChange,
  stats,
  showLibraryActions = false,
}: {
  mode: DownloadVideoCodec;
  onChange: (mode: DownloadVideoCodec) => void;
  copyResolution: CompatCopyResolution;
  onCopyResolutionChange: (value: CompatCopyResolution) => void;
  stats?: SystemStats | null;
  /** Settings page: show library size estimates and bulk actions. */
  showLibraryActions?: boolean;
}) {
  const hw = hardwareSummary(stats);
  const [av1Here, setAv1Here] = useState<boolean | null>(null);

  useEffect(() => {
    let cancelled = false;
    probeDecodeSupport()
      .then((s) => !cancelled && setAv1Here(s.av1Supported))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const fullRes = copyResolution === "source";
  const modes = MODES.map((m) =>
    m.id === "sidecar" && fullRes ? { ...m, ...SIDECAR_FULL_RES } : m
  );
  const selected = modes.find((m) => m.id === mode) ?? modes[0];

  return (
    <div>
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-medium text-gray-200">
        Playback compatibility
        <a
          href={withBase("/wiki/guides/downloads/#compatibility-codecs")}
          className="text-xs font-normal text-accent underline underline-offset-2"
        >
          Learn more
        </a>
      </p>

      {/* Hardware detection */}
      <div className="ui-panel mt-3 rounded-lg border border-ink-700 bg-ink-900 px-3 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="text-gray-400">
            GPU:{" "}
            {hw.gpuName ? (
              <span
                className={hw.hasGpuEncode ? "text-success" : "text-warning"}
              >
                {hw.gpuName}
                {hw.hasGpuEncode
                  ? " — usable for encoding"
                  : " — not usable by Horde"}
              </span>
            ) : hw.hasGpuEncode ? (
              // Members get no GPU name from /api/system/stats, only whether it encodes.
              <span className="text-success">usable for encoding</span>
            ) : stats ? (
              <span className="text-gray-300">None detected</span>
            ) : (
              <span className="text-muted">Checking…</span>
            )}
          </span>
          {stats?.encode && (
            <span className="text-gray-400">
              Encoder: <span className="text-gray-300">{hw.encoderLabel}</span>
            </span>
          )}
          {av1Here != null && (
            <span className="text-gray-400">
              This device:{" "}
              <span className={av1Here ? "text-success" : "text-warning"}>
                {av1Here ? "can play AV1" : "can’t play AV1"}
              </span>
            </span>
          )}
        </div>
        {hw.gpuVisibleButUnusable && (
          <p className="mt-1.5 text-warning">
            Pass the GPU into the horde container and restart it.
          </p>
        )}
      </div>

      {/* Modes */}
      <div
        className="mt-3 grid gap-2 sm:grid-cols-2"
        role="radiogroup"
        aria-label="Playback compatibility"
      >
        {modes.map((m) => {
          const active = m.id === mode;
          return (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={active}
              onClick={() => onChange(m.id)}
              className={`ui-panel ui-interactive flex flex-col items-start rounded-lg border px-3 py-2.5 text-left transition-colors ${
                active
                  ? "border-accent/60 bg-accent/10"
                  : "border-ink-700 bg-ink-900 hover:border-accent/50"
              }`}
            >
              <span className="flex items-center gap-2">
                <span
                  className={`h-3.5 w-3.5 shrink-0 rounded-full border ${
                    active
                      ? "border-accent bg-accent shadow-[inset_0_0_0_2px_rgb(0_0_0/0.6)]"
                      : "border-gray-500"
                  }`}
                />
                <span className="text-sm font-medium text-gray-100">
                  {m.title}
                </span>
              </span>
              {m.badge && (
                <span className="mt-1 block text-[11px] font-medium text-accent">
                  {m.badge}
                </span>
              )}
              <span className="mt-1 block text-xs text-gray-400">
                {m.summary}
              </span>
              <span className="mt-2 flex flex-wrap gap-1.5">
                <Pill kind="Storage" {...m.storage} />
                <Pill kind="Server work" {...m.compute} />
              </span>
            </button>
          );
        })}
      </div>

      {mode !== "h264_native" && (
        <CopyResolutionChoice
          mode={mode}
          value={copyResolution}
          onChange={onCopyResolutionChange}
        />
      )}

      <ModeWarnings
        mode={selected}
        hw={hw}
        stats={stats}
        av1Here={av1Here}
        fullResCopies={fullRes}
      />

      {showLibraryActions && (
        <LibraryActions
          mode={mode}
          hasGpuEncode={hw.hasGpuEncode}
          copyResolution={copyResolution}
        />
      )}
    </div>
  );
}

function CopyResolutionChoice({
  mode,
  value,
  onChange,
}: {
  mode: DownloadVideoCodec;
  value: CompatCopyResolution;
  onChange: (value: CompatCopyResolution) => void;
}) {
  const options: { id: CompatCopyResolution; title: string }[] = [
    { id: "1080p", title: "Up to 1080p" },
    { id: "source", title: "Full resolution" },
  ];
  return (
    <div className="mt-3">
      <p className="text-xs font-medium text-gray-300">
        {mode === "sidecar"
          ? "H.264 copy resolution"
          : "Resolution of on-demand H.264 copies"}
      </p>
      <div
        className="mt-1.5 flex flex-wrap gap-1.5"
        role="radiogroup"
        aria-label="H.264 copy resolution"
      >
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            role="radio"
            aria-checked={value === o.id}
            onClick={() => onChange(o.id)}
            className={value === o.id ? CHIP_ACTIVE : CHIP}
          >
            {o.title}
          </button>
        ))}
      </div>
      {value === "source" && (
        <p className="mt-1 text-xs text-muted">
          Bigger files, and much more GPU time for 1440p and 4K.
        </p>
      )}
    </div>
  );
}

function ModeWarnings({
  mode,
  hw,
  stats,
  av1Here,
  fullResCopies,
}: {
  mode: ModeInfo;
  hw: ReturnType<typeof hardwareSummary>;
  stats?: SystemStats | null;
  av1Here: boolean | null;
  fullResCopies: boolean;
}) {
  const known = stats != null;
  const out: string[] = [];

  if (known && !hw.hasGpuEncode && mode.needsGpu === "required") {
    out.push(
      `No GPU encoder: a 20-minute 4K video can take 20–90+ minutes on ${cpuLabel(stats)}. ` +
        (mode.id === "sidecar"
          ? "“Up to 1080p” fits better."
          : "“H.264 only, up to 1080p” fits better.")
    );
  }
  if (known && !hw.hasGpuEncode && fullResCopies && mode.needsGpu === "none") {
    out.push(
      `No GPU encoder: full-resolution copies are very slow on ${cpuLabel(stats)}. “Up to 1080p” fits better.`
    );
  }
  if (known && !hw.hasGpuEncode && mode.needsGpu === "partial") {
    out.push(
      `No GPU encoder: copies for existing videos and imports take minutes each on ${cpuLabel(stats)}.`
    );
  }
  if (mode.id === "av1" && av1Here === false) {
    out.push("This device can’t play AV1. “AV1 + H.264 copy” fits better.");
  }

  if (!out.length) return null;
  return (
    <div className="mt-2 space-y-1.5">
      {out.map((text) => (
        <p key={text} className="text-xs text-warning">
          {text}
        </p>
      ))}
    </div>
  );
}

function LibraryActions({
  mode,
  hasGpuEncode,
  copyResolution,
}: {
  mode: DownloadVideoCodec;
  hasGpuEncode: boolean;
  copyResolution: CompatCopyResolution;
}) {
  const queryClient = useQueryClient();
  // Polls every 3 s while the server still has H.264 jobs queued or running.
  const summary = useCompatSummary().data ?? null;
  const [busy, setBusy] = useState(false);
  const [confirmConvert, setConfirmConvert] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.compat.summary });
  }, [queryClient]);

  // The server sizes estimates with the saved copy resolution; refetch once
  // the debounced settings sync (300 ms) has landed.
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    const t = window.setTimeout(refresh, 800);
    return () => window.clearTimeout(t);
  }, [copyResolution, refresh]);

  if (!summary || summary.videos === 0) return null;

  const run = (fn: () => Promise<{ queued: number }>, label: string) => {
    setBusy(true);
    setMessage(null);
    fn()
      .then((r) =>
        setMessage(
          r.queued
            ? `${label}: queued ${plural(r.queued, "video", "videos")}.`
            : `${label}: nothing new to queue.`
        )
      )
      .catch((e: unknown) =>
        setMessage(e instanceof Error ? e.message : "Request failed")
      )
      .finally(() => {
        setBusy(false);
        setConfirmConvert(false);
        refresh();
      });
  };

  const cancel = (kind: "compat" | "convert") => {
    api
      .cancelCompatJobs(kind)
      .then((r) =>
        setMessage(`Cancelled ${plural(r.cancelled, "job", "jobs")}.`)
      )
      .catch(() => undefined)
      .finally(refresh);
  };

  const compatPending = summary.queued + summary.running;
  const convertPending = summary.convert_queued + summary.convert_running;

  return (
    <div className="ui-panel mt-4 space-y-3 rounded-lg border border-ink-700 bg-ink-900 px-3 py-3 text-xs">
      <p className="text-gray-400">
        Library: {plural(summary.videos, "video", "videos")},{" "}
        {formatSize(summary.library_bytes)}
        {summary.compat_ready > 0 &&
          ` · ${summary.compat_ready} H.264 copies (${formatSize(summary.compat_bytes)})`}
        {summary.unprobed > 0 && ` · checking codecs of ${summary.unprobed}…`}
      </p>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm text-gray-200">
            Create H.264 copies for the library
          </p>
          <p className="text-muted">
            {summary.compat_missing > 0
              ? `${plural(summary.compat_missing, "video has", "videos have")} none. About +${formatSize(summary.compat_missing_est_bytes)}, ` +
                (hasGpuEncode
                  ? "converted on the GPU"
                  : "converted on the CPU (slow)")
              : "Every video already plays on older devices."}
          </p>
        </div>
        {compatPending > 0 ? (
          <span className="flex items-center gap-2 text-gray-300">
            {summary.running} running · {summary.queued} queued
            <button
              type="button"
              className={PANEL_BTN}
              onClick={() => cancel("compat")}
            >
              Cancel
            </button>
          </span>
        ) : (
          <button
            type="button"
            className={PANEL_BTN}
            disabled={busy || summary.compat_missing === 0}
            onClick={() => run(api.startCompatBackfill, "H.264 copies")}
          >
            {summary.compat_missing === 1
              ? "Create 1 copy"
              : `Create ${summary.compat_missing || ""} copies`}
          </button>
        )}
      </div>

      {mode === "h264_convert" && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ink-700 pt-3">
          <div className="min-w-0">
            <p className="text-sm text-gray-200">Convert library to H.264</p>
            <p className="text-muted">
              {summary.convertible > 0
                ? `Replaces ${plural(summary.convertible, "AV1/VP9 original", "AV1/VP9 originals")} (${formatSize(summary.convertible_bytes)}). ` +
                  "4K files grow 2–3×. The only way back is to download them again."
                : "Every original is already H.264."}
            </p>
            {!hasGpuEncode && summary.convertible > 0 && (
              <p className="text-warning">
                No GPU encoder: this could take days.
              </p>
            )}
          </div>
          {convertPending > 0 ? (
            <span className="flex items-center gap-2 text-gray-300">
              {summary.convert_running} running · {summary.convert_queued}{" "}
              queued
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() => cancel("convert")}
              >
                Cancel
              </button>
            </span>
          ) : confirmConvert ? (
            <span className="flex items-center gap-2">
              <button
                type="button"
                className="rounded-lg border border-danger/50 bg-danger/15 px-3 py-1.5 text-sm text-danger hover:bg-danger/25"
                disabled={busy}
                onClick={() => run(api.convertLibraryToH264, "Conversion")}
              >
                Replace {plural(summary.convertible, "original", "originals")}
              </button>
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() => setConfirmConvert(false)}
              >
                Keep originals
              </button>
            </span>
          ) : (
            <button
              type="button"
              className={PANEL_BTN}
              disabled={busy || summary.convertible === 0}
              onClick={() => setConfirmConvert(true)}
            >
              Convert library…
            </button>
          )}
        </div>
      )}

      {message && <p className="text-gray-400">{message}</p>}
    </div>
  );
}
