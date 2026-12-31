import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useUpdateAppSettings } from "../queries/app";
import { dataOrNull, useSystemStats } from "../queries/status";
import Collapse from "../components/Collapse";
import HelpTip from "../components/HelpTip";
import {
  flushSettingsSync,
  markSetupCompleted,
  useSettings,
  type Settings,
} from "../hooks/useSettings";
import type { HealthStats, SystemStats } from "../types";
import { formatSize } from "../utils";
import { getItem, removeItem, setItem } from "../storage";
import type { DownloadVideoCodec } from "../hooks/settings/types";
import PlaybackCompatPicker from "./settings/PlaybackCompatPicker";
import ThemePalettePicker from "./settings/ThemePalettePicker";
import { Toggle } from "./settings/ui";
import ThemedSelect from "../components/ThemedSelect";
import { DEFAULT_PRESET_OPTIONS } from "../presets";
import TakeoutImport from "../components/takeout/TakeoutImport";
import { INPUT, INPUT_KEY, PANEL_BTN } from "./settings/constants";
import {
  COMPATIBLE_PROVIDERS_TIP,
  keyMismatch,
  keyProviderLabel,
  providerFor,
  providerLabel,
  readEndpointInput,
} from "./settings/aiProviders";
import { button } from "../components/buttons";
import { probeDecodeSupport } from "../utils/decodeCapability";
import { STEPS, wizardSteps, type Step } from "./setupSteps";
import { withBase } from "../basePath";

type AiChoice = "skip" | "connect" | "bundled";

/** The compose service `docker compose --profile ai up -d` starts. */
const BUNDLED_OLLAMA_URL = "http://ollama:11434/v1";

const STEP_TITLE: Record<Step, string> = {
  welcome: "Welcome",
  downloads: "Downloads",
  playback: "Your devices",
  look: "Look",
  ai: "AI (optional)",
  youtube: "YouTube history (optional)",
  done: "You’re set",
};

const STEP_MS = 300;

// The step survives leaving and opening Horde again in the same tab.
const STEP_KEY = "horde.setupStep";
function savedStep(): Step {
  const saved = getItem(STEP_KEY, "session");
  return STEPS.find((s) => s === saved) ?? "welcome";
}

/** Each step is a history entry, so that Back goes one step back. */
interface StepEntry {
  step: Step;
  /** How many of the wizard's entries are before this one. */
  before: number;
}

type Device = "computers" | "apple" | "tv";
const DEVICES: { id: Device; label: string }[] = [
  { id: "computers", label: "Computers and Android phones" },
  { id: "apple", label: "iPhones, iPads or Macs" },
  { id: "tv", label: "Smart TVs, Chromecast or game consoles" },
];

/** The mode that plays on every device chosen: older iPhones, iPads and Macs
 * and most TVs cannot decode AV1, so those get an H.264 copy too. */
function modeForDevices(devices: Set<Device>): DownloadVideoCodec {
  return devices.has("apple") || devices.has("tv") ? "sidecar" : "av1";
}

const PRIMARY_BTN = button("primary");
const GHOST_BTN = button("quiet");
const HEIGHT_EASE =
  "transition-[height] duration-300 ease-fluid motion-reduce:transition-none";

export default function Setup() {
  const navigate = useNavigate();
  const saveAppSettings = useUpdateAppSettings();
  const [settings, update] = useSettings();
  // The way in has no entry yet: it becomes the one of the step it opens on.
  const entry = useLocation().state as StepEntry | null;
  const step = entry?.step ?? savedStep();
  const before = entry?.before ?? 0;
  const replaceStep = (to: Step) =>
    navigate("/setup", { replace: true, state: { step: to, before } });
  const [devices, setDevices] = useState<Set<Device>>(new Set());
  const [health, setHealth] = useState<HealthStats | null>(null);
  const systemStats = dataOrNull(useSystemStats());
  const [av1Here, setAv1Here] = useState(false);
  const steps = useMemo(
    () => wizardSteps(health?.runtime, av1Here),
    [health?.runtime, av1Here]
  );
  const [finishing, setFinishing] = useState(false);
  const [aiChoice, setAiChoice] = useState<AiChoice>("skip");
  const [connectInput, setConnectInput] = useState("");
  const [connectKey, setConnectKey] = useState("");
  const [aiStatus, setAiStatus] = useState<string | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [leaving, setLeaving] = useState<Step | null>(null);
  const [dir, setDir] = useState<1 | -1>(1);
  const [moved, setMoved] = useState(false);
  const prevStepRef = useRef(step);
  const wrapRef = useRef<HTMLDivElement>(null);
  const incomingRef = useRef<HTMLDivElement>(null);
  const heightRef = useRef<number | null>(null);

  useEffect(() => {
    fetch(withBase("/api/health"))
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void probeDecodeSupport().then(
      (s) => !cancelled && setAv1Here(s.av1Supported)
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setItem(STEP_KEY, step, "session");
  }, [step]);

  useEffect(() => {
    // A reload can restore a step this install leaves out.
    if (!steps.includes(step)) replaceStep("look");
    else if (!entry) replaceStep(step);
  });

  useEffect(() => {
    if (step === prevStepRef.current) return;
    const from = prevStepRef.current;
    setDir(STEPS.indexOf(step) > STEPS.indexOf(from) ? 1 : -1);
    setLeaving(from);
    setMoved(true);
    prevStepRef.current = step;
    const t = window.setTimeout(() => setLeaving(null), STEP_MS + 20);
    return () => window.clearTimeout(t);
  }, [step]);

  useLayoutEffect(() => {
    const wrap = wrapRef.current;
    const inner = incomingRef.current;
    if (!wrap || !inner) return;

    const applyHeight = (next: number, animate: boolean) => {
      const from = heightRef.current;
      if (animate && from != null && from !== next) {
        wrap.style.height = `${from}px`;
        void wrap.offsetHeight;
      }
      wrap.style.height = `${next}px`;
      heightRef.current = next;
    };

    applyHeight(inner.offsetHeight, true);
    const ro = new ResizeObserver(() => {
      applyHeight(inner.offsetHeight, true);
    });
    ro.observe(inner);
    return () => ro.disconnect();
  }, [step]);

  const finish = async () => {
    if (finishing) return;
    setFinishing(true);
    try {
      await flushSettingsSync();
      await saveAppSettings({ setup_completed: true });
      removeItem(STEP_KEY, "session");
      markSetupCompleted();
      // From here on /setup leads home, and so does the wizard's first entry:
      // Back from there does not go through the steps.
      if (before > 0) navigate(-before);
      else navigate("/", { replace: true });
    } catch {
      setFinishing(false);
    }
  };

  const stepIndex = steps.indexOf(step);
  const animating = leaving != null;
  const goNext = () => {
    if (animating) return;
    navigate("/setup", {
      state: {
        step: steps[Math.min(stepIndex + 1, steps.length - 1)],
        before: before + 1,
      } satisfies StepEntry,
    });
  };
  const goBack = () => {
    if (animating) return;
    if (before > 0) navigate(-1);
    else replaceStep(steps[Math.max(stepIndex - 1, 0)]);
  };

  /**
   * Test an endpoint and save it with models: the preset's suggestions, an
   * Ollama server's GPU-sized picks (downloaded in the background), or the
   * first models the server lists.
   */
  const connectAi = async (
    url: string,
    key: string,
    presetModels?: {
      chat?: string;
      embed?: string;
    }
  ) => {
    setAiBusy(true);
    setAiStatus(null);
    try {
      const result = await api.testAiConnection({
        base_url: url,
        api_key: key || null,
      });
      if (!result.ok) {
        setAiStatus(result.detail || "Could not reach that server.");
        return;
      }
      const saved = result.base_url ?? url;
      const listed = result.models ?? [];
      const embeds = result.embedding_models ?? [];
      const isOllama = result.kind === "ollama";
      const chat =
        presetModels?.chat ||
        (isOllama ? "llama3.2:3b" : "") ||
        listed.find((m) => !embeds.some((e) => e.id === m.id))?.id ||
        "";
      const embed =
        presetModels?.embed ||
        (isOllama ? "nomic-embed-text" : "") ||
        embeds[0]?.id ||
        "";
      await saveAppSettings({
        ai: {
          enabled: true,
          base_url: saved,
          api_key: key,
          chat_model: chat,
          embed_model: embed,
        },
      });
      if (isOllama) {
        // Picks models that fit the Ollama GPU and starts downloading them.
        await api.applyAiWorkload();
        setAiStatus(
          "Connected to Ollama. Models are downloading in the background; AI features start once they finish."
        );
      } else {
        setAiStatus(
          chat
            ? `Connected to ${providerLabel(saved, result.kind)}. You can continue.`
            : `Connected to ${providerLabel(saved, result.kind)}. Pick the models later in Settings → AI.`
        );
      }
      goNext();
    } catch (err) {
      setAiStatus(
        err instanceof Error ? err.message : "Connection test failed."
      );
    } finally {
      setAiBusy(false);
    }
  };

  const saveConnect = async () => {
    const read = readEndpointInput(connectInput);
    if ("error" in read) {
      setAiStatus(read.error);
      return;
    }
    const mismatch = read.key ? "" : keyMismatch(read.url, connectKey.trim());
    if (mismatch) {
      setAiStatus(mismatch);
      return;
    }
    await connectAi(
      read.url,
      read.key ?? connectKey.trim(),
      read.provider ?? providerFor(read.url)
    );
  };

  const saveBundled = () => connectAi(BUNDLED_OLLAMA_URL, "");

  const panelProps: Omit<WizardPanelProps, "step"> = {
    steps,
    devices,
    setDevices,
    settings,
    update,
    health,
    systemStats,
    finishing,
    aiChoice,
    setAiChoice,
    connectInput,
    setConnectInput,
    connectKey,
    setConnectKey,
    aiStatus,
    setAiStatus,
    aiBusy,
    goNext,
    goBack,
    finish,
    saveConnect,
    saveBundled,
  };

  return (
    <div className="mx-auto max-w-xl px-4 py-10">
      <p className="text-xs font-semibold uppercase tracking-wider text-accent">
        Horde setup
      </p>
      <div className="mt-3 flex gap-1">
        {/* The administrator account was step 1: CreateAdmin. */}
        <span className="h-1 flex-1 rounded-full bg-accent" />
        {steps.map((id, i) => (
          <span
            key={id}
            className={`h-1 flex-1 rounded-full transition-colors duration-300 ease-fluid ${
              i <= stepIndex ? "bg-accent" : "bg-ink-700"
            }`}
          />
        ))}
      </div>

      <div
        ref={wrapRef}
        className={`relative mt-6 overflow-hidden ${HEIGHT_EASE}`}
      >
        {leaving != null ? (
          <div
            className={`pointer-events-none absolute inset-x-0 top-0 ${
              dir === 1 ? "wizard-step-out-next" : "wizard-step-out-prev"
            }`}
            aria-hidden
          >
            <WizardPanel step={leaving} {...panelProps} />
          </div>
        ) : null}
        <div
          ref={incomingRef}
          key={step}
          className={
            moved
              ? dir === 1
                ? "wizard-step-in-next"
                : "wizard-step-in-prev"
              : undefined
          }
        >
          <WizardPanel step={step} {...panelProps} />
        </div>
      </div>
    </div>
  );
}

type WizardPanelProps = {
  step: Step;
  steps: readonly Step[];
  devices: Set<Device>;
  setDevices: (next: Set<Device>) => void;
  settings: Settings;
  update: (patch: Partial<Settings>) => void;
  health: HealthStats | null;
  systemStats: SystemStats | null;
  finishing: boolean;
  aiChoice: AiChoice;
  setAiChoice: (choice: AiChoice) => void;
  connectInput: string;
  setConnectInput: (value: string) => void;
  connectKey: string;
  setConnectKey: (value: string) => void;
  aiStatus: string | null;
  setAiStatus: (value: string | null) => void;
  aiBusy: boolean;
  goNext: () => void;
  goBack: () => void;
  finish: () => void | Promise<void>;
  saveConnect: () => void | Promise<void>;
  saveBundled: () => void | Promise<void>;
};

function WizardPanel({
  step,
  steps,
  devices,
  setDevices,
  settings,
  update,
  health,
  systemStats,
  finishing,
  aiChoice,
  setAiChoice,
  connectInput,
  setConnectInput,
  connectKey,
  setConnectKey,
  aiStatus,
  setAiStatus,
  aiBusy,
  goNext,
  goBack,
  finish,
  saveConnect,
  saveBundled,
}: WizardPanelProps) {
  const stepIndex = steps.indexOf(step);
  return (
    <div>
      <h1 className="text-2xl font-semibold text-gray-100">
        {STEP_TITLE[step]}
      </h1>
      <p className="mt-1 text-xs text-muted">
        Step {stepIndex + 2} of {steps.length + 1}
      </p>

      <div className="mt-8 space-y-4">
        {step === "welcome" && (
          <>
            <p className="text-sm text-gray-300">
              Horde is a self-hosted media archive. Everyone signs in with their
              own account and keeps their own watch history; as the
              administrator you choose who can delete, download and change
              settings.
            </p>
            <div className="rounded-lg border border-ink-700 bg-ink-950/60 px-4 py-3 text-sm text-gray-300">
              <p>
                Library:{" "}
                <span className="text-gray-100">
                  {health
                    ? `${health.library_video_count} video${
                        health.library_video_count === 1 ? "" : "s"
                      }`
                    : "…"}
                </span>
              </p>
              <p className="mt-1">
                Disk free:{" "}
                <span className="text-gray-100">
                  {health?.disk
                    ? `${formatSize(health.disk.free_bytes) || "0 B"} of ${
                        formatSize(health.disk.total_bytes) || "0 B"
                      }`
                    : "…"}
                </span>
              </p>
            </div>
            {health?.wiki_available ? (
              <p className="text-xs text-muted">
                Docs stay available at{" "}
                <a
                  href={withBase("/wiki/")}
                  target="_blank"
                  rel="noreferrer"
                  className="text-accent hover:underline"
                >
                  /wiki/
                </a>
                .
              </p>
            ) : null}
          </>
        )}

        {step === "downloads" && (
          <>
            <p className="text-sm text-gray-400">
              New downloads use these defaults. You can change them later in
              Settings → Library.
            </p>
            <div className="flex items-center justify-between gap-4">
              <span>
                <span className="block text-sm font-medium text-gray-200">
                  Default quality
                </span>
                <span className="block text-xs text-muted">
                  Used when you start a download. Best available keeps the
                  highest resolution each video offers.
                </span>
              </span>
              <ThemedSelect
                aria-label="Default quality"
                value={settings.defaultDownloadPreset}
                options={DEFAULT_PRESET_OPTIONS}
                onChange={(value) => update({ defaultDownloadPreset: value })}
                className="w-full min-w-40 max-w-56"
              />
            </div>
            <label className="flex items-center justify-between gap-4">
              <span>
                <span className="block text-sm font-medium text-gray-200">
                  Normalize volume on download
                </span>
                <span className="block text-xs text-muted">
                  Apply loudness normalization when saving new videos (requires
                  ffmpeg).
                </span>
              </span>
              <Toggle
                checked={settings.normalizeVolumeOnDownload}
                onChange={() =>
                  update({
                    normalizeVolumeOnDownload:
                      !settings.normalizeVolumeOnDownload,
                  })
                }
              />
            </label>
          </>
        )}

        {step === "playback" && (
          <>
            <p className="text-sm text-gray-400">
              Tick what people will watch on, and Horde picks a video format
              that plays there. You can change this later in Settings → Library,
              and switching never deletes videos.
            </p>
            <fieldset className="space-y-2">
              <legend className="mb-2 text-sm font-medium text-gray-200">
                What will people watch on?
              </legend>
              {DEVICES.map((d) => (
                <label
                  key={d.id}
                  className="flex items-center gap-2 text-sm text-gray-300"
                >
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-accent"
                    checked={devices.has(d.id)}
                    onChange={(e) => {
                      const next = new Set(devices);
                      if (e.target.checked) next.add(d.id);
                      else next.delete(d.id);
                      setDevices(next);
                      if (next.size > 0) {
                        update({ downloadVideoCodec: modeForDevices(next) });
                      }
                    }}
                  />
                  {d.label}
                </label>
              ))}
              {devices.size > 0 && (
                <p className="text-xs text-muted" role="status">
                  {modeForDevices(devices) === "sidecar"
                    ? "Picked AV1 + H.264 copy below: some of these devices cannot play AV1, YouTube’s newest video format, so each video also gets a copy in H.264, which plays everywhere. That takes more disk space."
                    : "Picked AV1 only below: these devices play AV1, YouTube’s newest video format, and it keeps files smallest."}
                </p>
              )}
            </fieldset>
            <p className="text-sm text-gray-400">
              You can leave everything below as it is, unless you know video
              formats and want another one.
            </p>
            <PlaybackCompatPicker
              mode={settings.downloadVideoCodec}
              onChange={(id) => update({ downloadVideoCodec: id })}
              copyResolution={settings.compatCopyResolution}
              onCopyResolutionChange={(v) =>
                update({ compatCopyResolution: v })
              }
              stats={systemStats}
            />
          </>
        )}

        {step === "look" && (
          <>
            <p className="text-sm text-gray-400">
              Pick a color palette. Fonts, backgrounds, and custom CSS live in
              Settings → Appearance.
            </p>
            <ThemePalettePicker
              theme={settings.theme}
              onChange={(theme) => update({ theme })}
            />
          </>
        )}

        {step === "ai" && (
          <>
            <p className="text-sm text-gray-400">
              AI is optional: summaries, chapters, chat about a video, smarter
              tags and semantic search. Skip for now and set it up later in
              Settings → AI.
            </p>
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { id: "skip" as const, label: "Skip for now" },
                  { id: "connect" as const, label: "Connect a provider" },
                  { id: "bundled" as const, label: "Run Ollama for me" },
                ] as const
              )
                // The bundled Ollama is a Compose service; a desktop has none.
                .filter(
                  (opt) => opt.id !== "bundled" || health?.runtime !== "desktop"
                )
                .map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setAiChoice(opt.id);
                      setAiStatus(null);
                    }}
                    className={
                      aiChoice === opt.id
                        ? "ui-panel rounded-lg border border-accent/50 bg-accent/15 px-3 py-1.5 text-sm text-accent"
                        : PANEL_BTN
                    }
                  >
                    {opt.label}
                  </button>
                ))}
            </div>
            <Collapse open={aiChoice === "connect"}>
              <div className="space-y-2 pt-2">
                <p className="text-xs text-muted">
                  Paste an API key from a cloud provider (no GPU needed; titles,
                  captions and chat messages are sent to it) or the address of
                  an AI server you run.{" "}
                  {health?.runtime === "desktop" ? (
                    <>
                      A local Ollama is at{" "}
                      <span className="font-mono">http://localhost:11434</span>;
                      for another PC use its LAN address.
                    </>
                  ) : (
                    <>
                      Horde runs in Docker, so use{" "}
                      <span className="font-mono">host.docker.internal</span>{" "}
                      for a server on this machine, or the LAN address of
                      another PC.
                    </>
                  )}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type={keyProviderLabel(connectInput) ? "password" : "text"}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="API key or server URL"
                    aria-label="API key or server URL"
                    value={connectInput}
                    onChange={(e) => {
                      setConnectInput(e.target.value);
                      setAiStatus(null);
                    }}
                    className={INPUT}
                  />
                  <HelpTip text={COMPATIBLE_PROVIDERS_TIP} />
                  {!keyProviderLabel(connectInput) && (
                    <input
                      type="password"
                      autoComplete="off"
                      placeholder="API key (if it needs one)"
                      aria-label="API key"
                      value={connectKey}
                      onChange={(e) => {
                        setConnectKey(e.target.value);
                        setAiStatus(null);
                      }}
                      className={INPUT_KEY}
                    />
                  )}
                  <button
                    type="button"
                    disabled={aiBusy}
                    onClick={() => void saveConnect()}
                    className={PANEL_BTN}
                  >
                    {aiBusy ? "Connecting…" : "Connect"}
                  </button>
                </div>
                {keyProviderLabel(connectInput) && (
                  <p className="text-xs text-muted">
                    {keyProviderLabel(connectInput)} key
                  </p>
                )}
              </div>
            </Collapse>
            <Collapse open={aiChoice === "bundled"}>
              <div className="space-y-2 pt-2">
                <p className="text-xs text-muted">
                  Horde’s compose file defines an optional Ollama container, but
                  it is not installed or started by default. This command
                  downloads the Ollama image the first time (a large download)
                  and starts it next to Horde. Run it in a terminal on the
                  server (SSH or the TrueNAS shell, not Dockge’s Bash button),
                  from the Horde folder that holds{" "}
                  <span className="font-mono">docker-compose.yml</span>. If
                  Docker answers &ldquo;permission denied&rdquo;, put{" "}
                  <span className="font-mono">sudo</span> in front.
                </p>
                <pre className="ui-panel overflow-x-auto rounded-lg border border-ink-700 bg-ink-950 px-3 py-2 font-mono text-xs text-gray-200">
                  docker compose --profile ai up -d
                </pre>
                <p className="text-xs text-muted">
                  Then connect: Horde picks models that fit your GPU and
                  downloads them (a few GB). Without a GPU passed to the
                  container, Ollama runs on the CPU, which is slow
                  {health?.wiki_available ? (
                    <>
                      {" "}
                      (
                      <a
                        href={withBase("/wiki/ops/ai-setup/#gpu-templates")}
                        target="_blank"
                        rel="noreferrer"
                        className="text-accent hover:underline"
                      >
                        how to add a GPU
                      </a>
                      )
                    </>
                  ) : null}
                  .
                </p>
                <button
                  type="button"
                  disabled={aiBusy}
                  onClick={() => void saveBundled()}
                  className={PANEL_BTN}
                >
                  {aiBusy ? "Connecting…" : "Connect to the Ollama container"}
                </button>
              </div>
            </Collapse>
            {aiStatus ? (
              <p className="text-xs text-gray-400">{aiStatus}</p>
            ) : null}
          </>
        )}

        {step === "youtube" && (
          <>
            <p className="text-sm text-gray-400">
              Bring your YouTube watch history, subscriptions and playlists from
              Google Takeout. Videos you watched there are marked as watched and
              shape your recommendations. It’s all just for your account; anyone
              else can import their own in Settings → Library.
            </p>
            <TakeoutImport onFinished={goNext} />
          </>
        )}

        {step === "done" && (
          <p className="text-sm text-gray-300">
            {(health?.library_video_count ?? 0) > 0
              ? "Your library is ready. Open Home to keep watching, or Downloads when you want to add more. Everything else is in Settings."
              : "Home shows what to do first: download a video, subscribe to a channel or bring in videos you already have. Everything else is in Settings."}
          </p>
        )}
      </div>

      <div className="mt-10 flex flex-wrap items-center gap-2">
        {step !== "welcome" && (
          <button type="button" onClick={goBack} className={GHOST_BTN}>
            Back
          </button>
        )}
        <div className="ml-auto flex flex-wrap gap-2">
          {step === "welcome" && (
            <button
              type="button"
              onClick={() => void finish()}
              disabled={finishing}
              className={GHOST_BTN}
            >
              Use defaults
            </button>
          )}
          {step !== "done" && (step !== "ai" || aiChoice === "skip") && (
            <button type="button" onClick={goNext} className={PRIMARY_BTN}>
              Continue
            </button>
          )}
          {step === "ai" && aiChoice !== "skip" && (
            <button type="button" onClick={goNext} className={GHOST_BTN}>
              Skip for now
            </button>
          )}
          {step === "done" && (
            <button
              type="button"
              onClick={() => void finish()}
              disabled={finishing}
              className={PRIMARY_BTN}
            >
              {finishing
                ? "Saving…"
                : (health?.library_video_count ?? 0) > 0
                  ? "Open library"
                  : "Get started"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
