import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { moveInQueue } from "../queueOrder";
import { describeError } from "../apiErrors";
import {
  ApiError,
  api,
  deviceDownloadFileUrl,
  triggerBrowserDownload,
} from "../api";
import { downloadErrorToast } from "../downloadErrors";
import { askedHere, askHere, settleHere } from "../offline/deviceJobs";
import { offlineManager } from "../offline/manager";
import { useSettings } from "../hooks/useSettings";
import { queryKeys } from "../queries/keys";
import { subscribeToQueue } from "../hooks/useJobEvents";
import type {
  DownloadBulkResult,
  DownloadDestination,
  DownloadJob,
  DownloadQueueStatus,
  ProgressEvent,
} from "../types";
import { heldReasonFor } from "../components/downloadJobCardState";
import { downloadProgressPercent } from "../utils";
import { useAuth } from "./AuthContext";
import { useToast } from "./ToastContext";

interface SubmitOverrides {
  title?: string;
  channel?: string;
  notes?: string;
  destination?: DownloadDestination;
}

interface DownloadContextValue {
  jobs: DownloadJob[];
  progress: Record<number, ProgressEvent>;
  activeCount: number;
  /** Mean percent (0–100) of the downloads running now; null when none is. */
  runningPercent: number | null;
  queuePaused: boolean;
  /** Set while queued downloads wait for disk space: the sentence to show. */
  queueHeldReason: string | null;
  submitDownload: (
    url: string,
    preset: string,
    overrides: SubmitOverrides
  ) => Promise<DownloadJob>;
  submitBulkDownloads: (
    urls: string[],
    preset: string,
    overrides?: Pick<SubmitOverrides, "destination">
  ) => Promise<DownloadBulkResult>;
  retryJob: (
    jobId: number,
    overrides?: SubmitOverrides
  ) => Promise<DownloadJob>;
  changeJobQuality: (jobId: number, preset: string) => Promise<DownloadJob>;
  updateJobOverrides: (
    jobId: number,
    overrides: SubmitOverrides & { notes?: string }
  ) => Promise<void>;
  cancelJob: (jobId: number) => Promise<void>;
  /** Take all waiting downloads off the queue (a member: their own). */
  cancelWaiting: () => Promise<void>;
  /** One quality for all waiting downloads (a member: their own). */
  changeWaitingQuality: (preset: string) => Promise<void>;
  /** Put a waiting download right after another one (null: first). */
  moveJob: (jobId: number, afterId: number | null) => Promise<void>;
  dismissJob: (jobId: number) => Promise<void>;
  /**
   * Clear one's own finished downloads (and automatic ones) off the list; with
   * `everyone`, other people's too. How many went and how many of other people
   * are left (told to an administrator only); null when it failed.
   */
  dismissFinishedJobs: (
    everyone?: boolean
  ) => Promise<{ cleared: number; others: number } | null>;
  pauseQueue: () => Promise<void>;
  resumeQueue: () => Promise<void>;
  /** Settles once the list is read. */
  refreshJobs: () => Promise<void>;
  onJobCompleted: (
    cb: (videoId: number | null, event?: ProgressEvent) => void
  ) => () => void;
}

const Ctx = createContext<DownloadContextValue | null>(null);

const NO_JOBS: DownloadJob[] = [];
const NO_PROGRESS: Record<number, ProgressEvent> = {};
/** Only while the SSE stream is down. */
const JOBS_FALLBACK_POLL_MS = 10_000;
const QUEUE_POLL_MS = 30_000;
/** Links the server takes per bulk request (MAX_BULK_ITEMS in schemas.py). */
const BULK_LIMIT = 1000;
const MOVE_JOB_KEY = ["downloads", "move"];
const noop = () => undefined;

const TERMINAL = new Set(["completed", "error", "cancelled"]);
const DUPLICATE_CODES = new Set([
  "already_queued",
  "already_downloading",
  "already_in_library",
]);

function jobStatus(job: DownloadJob, live?: ProgressEvent): string {
  // Prefer persisted terminal states over stale SSE snapshots.
  if (job.status === "completed" || job.status === "cancelled") {
    return job.status;
  }
  if (live?.status === "cancelled") {
    return "cancelled";
  }
  return live?.status ?? job.status;
}

function isActiveJob(job: DownloadJob, live?: ProgressEvent): boolean {
  const status = jobStatus(job, live);
  return (
    status === "queued" || status === "downloading" || status === "processing"
  );
}

/** A job past its download (post-processing) counts as fully downloaded. */
function runningDownloadsPercent(
  jobs: DownloadJob[],
  progress: Record<number, ProgressEvent>
): number | null {
  const percents = jobs.flatMap((job) => {
    const live = progress[job.id];
    const status = jobStatus(job, live);
    if (status === "processing") return [100];
    if (status !== "downloading") return [];
    return [
      downloadProgressPercent(
        live?.progress ?? job.progress,
        live?.downloaded_bytes,
        live?.total_bytes
      ),
    ];
  });
  if (percents.length === 0) return null;
  return percents.reduce((sum, p) => sum + p, 0) / percents.length;
}

function patchJobFromEvent(
  job: DownloadJob,
  event: ProgressEvent
): DownloadJob {
  return {
    ...job,
    title: event.title ?? job.title,
    channel: event.channel ?? job.channel,
    thumbnail_url: event.thumbnail_url ?? job.thumbnail_url,
    quality_preset: event.quality_preset ?? job.quality_preset,
    available_presets: event.available_presets ?? job.available_presets,
    looked_up: event.looked_up ?? job.looked_up,
    view_count: event.view_count ?? job.view_count,
    duration_sec: event.duration_sec ?? job.duration_sec,
    posted_at: event.posted_at ?? job.posted_at,
  };
}

export function DownloadProvider({ children }: { children: React.ReactNode }) {
  const { showToast, showError } = useToast();
  const [settings, updateSettings] = useSettings();
  const queryClient = useQueryClient();
  // The queue SSE stream is the primary feed; polling only covers it being down.
  const [streamConnected, setStreamConnected] = useState(false);

  const jobsQuery = useQuery({
    queryKey: queryKeys.downloads.jobs,
    queryFn: ({ signal }) => api.listJobs({ signal }),
    // Poll while the stream is down, and also when the last read failed: the
    // stream only pushes changes, so a list that never loaded would stay empty.
    refetchInterval: (query) =>
      streamConnected && query.state.status !== "error"
        ? false
        : JOBS_FALLBACK_POLL_MS,
  });
  const jobs = jobsQuery.data ?? NO_JOBS;
  const listed = jobsQuery.data !== undefined;
  const me = useAuth().user?.id ?? null;

  // Live progress per job: written only by SSE events and optimistic updates,
  // never fetched, so the query has no queryFn.
  const progress =
    useQuery({
      queryKey: queryKeys.downloads.progress,
      queryFn: skipToken,
      initialData: NO_PROGRESS,
      staleTime: Infinity,
      gcTime: Infinity,
    }).data ?? NO_PROGRESS;

  // Pause/resume is not pushed over SSE, so another device's change arrives by
  // this slow refetch (and on window focus).
  const queuePaused =
    useQuery({
      queryKey: queryKeys.downloads.queue,
      queryFn: ({ signal }) => api.getQueueStatus({ signal }),
      refetchInterval: QUEUE_POLL_MS,
      refetchOnWindowFocus: true,
    }).data?.paused ?? false;

  const setJobs = useCallback(
    (update: (prev: DownloadJob[]) => DownloadJob[]) => {
      queryClient.setQueryData<DownloadJob[]>(
        queryKeys.downloads.jobs,
        (prev) => update(prev ?? [])
      );
    },
    [queryClient]
  );
  const setProgress = useCallback(
    (
      update: (
        prev: Record<number, ProgressEvent>
      ) => Record<number, ProgressEvent>
    ) => {
      queryClient.setQueryData<Record<number, ProgressEvent>>(
        queryKeys.downloads.progress,
        (prev) => update(prev ?? NO_PROGRESS)
      );
    },
    [queryClient]
  );

  // Jobs this page has seen queued or running. The queue stream replays a
  // finished job's last state for a while after it ends, so only a job seen
  // before it finished may toast; otherwise every page load repeats old news.
  const seenActive = useRef<Set<number>>(new Set());
  useEffect(() => {
    for (const job of jobs) {
      if (!TERMINAL.has(job.status)) seenActive.current.add(job.id);
    }
  }, [jobs]);
  const toastedErrors = useRef<Set<number>>(new Set());
  const toastedCancelled = useRef<Set<number>>(new Set());
  const toastedSkipped = useRef<Set<number>>(new Set());
  const restartingJobs = useRef<Set<number>>(new Set());
  /** Device downloads asked for by id, and those that could not be saved. */
  const asking = useRef<Set<number>>(new Set());
  const refused = useRef<Set<number>>(new Set());
  const completionListeners = useRef<
    Set<(videoId: number | null, event?: ProgressEvent) => void>
  >(new Set());

  const saveDeviceJob = useCallback(
    (job: DownloadJob) => {
      if (me === null || !settleHere(job.id, me)) return;
      if (offlineManager.getSnapshot().unsupported) {
        triggerBrowserDownload(deviceDownloadFileUrl(job.id));
        return;
      }
      showToast(
        `Saving \u201c${job.title || "video"}\u201d for offline viewing`
      );
      offlineManager.downloadJob(job).catch((err) => {
        showError(`Could not save for offline: ${describeError(err)}`);
        // Not again by itself in this visit; the next one tries once more.
        refused.current.add(job.id);
        askHere([job.id], me);
      });
    },
    [me, showToast, showError]
  );

  // From the list, not the event: a phone that was away when its download
  // finished finds it here when Horde is opened again.
  useEffect(() => {
    if (me === null || !listed) return;
    const byId = new Map(jobs.map((job) => [job.id, job]));
    for (const id of askedHere(me)) {
      if (refused.current.has(id)) continue;
      const job = byId.get(id);
      if (job) {
        if (job.status === "completed") saveDeviceJob(job);
        continue;
      }
      // The list has the latest finished ones only: ask for the others.
      if (asking.current.has(id)) continue;
      asking.current.add(id);
      api
        .getJob(id)
        .then((found) => {
          if (found.status === "completed") saveDeviceJob(found);
          else if (TERMINAL.has(found.status)) settleHere(id, me);
        })
        .catch((err: unknown) => {
          if (err instanceof ApiError && err.status === 404) settleHere(id, me);
        })
        .finally(() => asking.current.delete(id));
    }
  }, [jobs, listed, me, saveDeviceJob]);

  // For a screen reader: a download of one's own that starts or is done, and
  // nothing in between. One that fails has its toast, which is read out, and so
  // has one that this device goes on to save.
  const [announcement, setAnnouncement] = useState("");
  const lastStatus = useRef<Map<number, string> | null>(null);
  useEffect(() => {
    if (!listed) return;
    const before = lastStatus.current;
    const now = new Map(jobs.map((j) => [j.id, jobStatus(j, progress[j.id])]));
    lastStatus.current = now;
    // The list as the page finds it is no news.
    if (!before) return;
    const news = jobs.flatMap((job) => {
      const was = before.get(job.id);
      const is = now.get(job.id);
      if (!job.mine || was === is) return [];
      const name = job.title_override ?? job.title ?? "a video";
      if (is === "downloading" && (was === undefined || was === "queued"))
        return [`Download started: ${name}`];
      if (is === "completed" && was && job.destination !== "device")
        return [`Download finished: ${name}`];
      return [];
    });
    if (news.length > 0) setAnnouncement(news.join(". "));
  }, [jobs, progress, listed]);

  /** Read the job list again unless a read is already in flight. */
  const refreshJobs = useCallback(
    () =>
      queryClient.refetchQueries(
        { queryKey: queryKeys.downloads.jobs, exact: true },
        { cancelRefetch: false }
      ),
    [queryClient]
  );

  /** Like refreshJobs, but a read already under way is too old to count. */
  const rereadJobs = useCallback(() => {
    void queryClient.refetchQueries({
      queryKey: queryKeys.downloads.jobs,
      exact: true,
    });
  }, [queryClient]);

  const syncQueue = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: queryKeys.downloads.queue,
    });
  }, [queryClient]);

  const refreshJob = useCallback(
    (jobId: number) => {
      api
        .getJob(jobId)
        .then((fresh) => {
          setJobs((prev) => prev.map((j) => (j.id === fresh.id ? fresh : j)));
          if (fresh.status === "completed") {
            setProgress((prev) => ({
              ...prev,
              [jobId]: {
                status: "completed",
                progress: 100,
                video_id: fresh.video_id ?? undefined,
                title: fresh.title ?? undefined,
                destination: fresh.destination,
              },
            }));
          }
        })
        .catch(() => undefined);
    },
    [setJobs, setProgress]
  );

  /** Save these here once done (see offline/deviceJobs); some may be already. */
  const expectOnDevice = useCallback(
    (added: DownloadJob[]) => {
      const ids = added
        // Not one an administrator retries for somebody else.
        .filter((job) => job.destination === "device" && job.mine)
        .map((job) => job.id);
      if (me !== null) askHere(ids, me);
      ids.forEach((id) => refused.current.delete(id));
      const live = queryClient.getQueryData<Record<number, ProgressEvent>>(
        queryKeys.downloads.progress
      );
      ids
        .filter((id) => live?.[id]?.status === "completed")
        .forEach(refreshJob);
    },
    [me, queryClient, refreshJob]
  );

  const handleQueueEvent = useCallback(
    (event: ProgressEvent) => {
      const jobId = event.job_id;
      if (jobId == null) return;

      if (event.reason === "queue_cancelled") {
        rereadJobs();
        syncQueue();
        return;
      }

      if (event.status === "skipped" && event.reason === "shorts") {
        if (!toastedSkipped.current.has(jobId)) {
          toastedSkipped.current.add(jobId);
          showToast("Don’t watch shorts");
        }
        setJobs((prev) => prev.filter((j) => j.id !== jobId));
        setProgress((prev) => {
          const next = { ...prev };
          delete next[jobId];
          return next;
        });
        return;
      }

      if (restartingJobs.current.has(jobId) && event.status === "cancelled") {
        return;
      }

      setProgress((prev) => ({
        ...prev,
        [jobId]: { ...prev[jobId], ...event },
      }));
      const cached = queryClient.getQueryData<DownloadJob[]>(
        queryKeys.downloads.jobs
      );
      if (cached && !cached.some((j) => j.id === jobId)) {
        // A job another client added: the event is all we know of it so far.
        refreshJobs();
      } else if (
        event.title ||
        event.channel ||
        event.thumbnail_url ||
        event.quality_preset ||
        event.available_presets ||
        event.looked_up
      ) {
        setJobs((prev) =>
          prev.map((j) => (j.id === jobId ? patchJobFromEvent(j, event) : j))
        );
      }

      if (!TERMINAL.has(event.status)) {
        seenActive.current.add(jobId);
        return;
      }
      // Set for administrators, on other people's downloads.
      const owner = cached?.find((j) => j.id === jobId)?.requested_by;
      const say = (text: string) =>
        showToast(owner ? `${owner}\u2019s download: ${text}` : text);
      refreshJob(jobId);
      const announce = seenActive.current.has(jobId);
      if (event.status === "completed") {
        const videoId = event.video_id ?? null;
        completionListeners.current.forEach((cb) => cb(videoId, event));
        if (announce && event.quality_warning) {
          say(event.quality_warning);
        }
        return;
      }
      if (event.status === "cancelled") {
        if (
          announce &&
          !restartingJobs.current.has(jobId) &&
          !toastedCancelled.current.has(jobId)
        ) {
          toastedCancelled.current.add(jobId);
          say("Cancelled");
        }
        return;
      }
      if (
        announce &&
        event.status === "error" &&
        !toastedErrors.current.has(jobId)
      ) {
        if (restartingJobs.current.has(jobId)) return;
        toastedErrors.current.add(jobId);
        say(downloadErrorToast(event.error_kind, event.error));
      }
    },
    [
      queryClient,
      refreshJob,
      refreshJobs,
      rereadJobs,
      syncQueue,
      showToast,
      setJobs,
      setProgress,
    ]
  );

  const handleQueueEventRef = useRef(handleQueueEvent);
  handleQueueEventRef.current = handleQueueEvent;

  useEffect(() => {
    let wasDown = false;
    return subscribeToQueue(
      (event) => handleQueueEventRef.current(event),
      (open) => {
        setStreamConnected(open);
        if (!open) {
          wasDown = true;
        } else if (wasDown) {
          // Events were missed while the stream was down: read the lists again.
          wasDown = false;
          void queryClient.invalidateQueries({
            queryKey: queryKeys.downloads.jobs,
          });
          syncQueue();
        }
      }
    );
  }, [queryClient, syncQueue]);

  const { mutateAsync: submitAsync } = useMutation({
    mutationFn: (v: {
      url: string;
      preset: string;
      overrides: SubmitOverrides;
    }) =>
      api.createDownload(v.url, v.preset, {
        title_override: v.overrides.title?.trim() || undefined,
        channel_override: v.overrides.channel?.trim() || undefined,
        notes_pending: v.overrides.notes?.trim() || undefined,
        normalize_volume: settings.normalizeVolumeOnDownload,
        video_codec: settings.downloadVideoCodec,
        destination: v.overrides.destination ?? "library",
      }),
    onSuccess: (job, v) => {
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
      expectOnDevice([job]);
      syncQueue();
      if (v.overrides.channel?.trim()) {
        updateSettings({ lastCustomChannel: v.overrides.channel.trim() });
      }
    },
    onError: (err) => {
      // Duplicates are expected, so say so; the caller shows any other error.
      if (
        err instanceof ApiError &&
        err.code &&
        DUPLICATE_CODES.has(err.code)
      ) {
        showToast(err.message);
      }
    },
  });

  const { mutateAsync: bulkAsync } = useMutation({
    mutationFn: async (v: {
      urls: string[];
      preset: string;
      destination?: DownloadDestination;
    }) => {
      const total: DownloadBulkResult = {
        jobs: [],
        skipped: 0,
        skips: [],
        cancelled: false,
      };
      for (let i = 0; i < v.urls.length; i += BULK_LIMIT) {
        const part = await api
          .bulkCreateDownloads(v.urls.slice(i, i + BULK_LIMIT), v.preset, {
            destination: v.destination ?? "library",
            normalize_volume: settings.normalizeVolumeOnDownload,
            video_codec: settings.downloadVideoCodec,
          })
          .catch((err: unknown) => {
            const queued = total.jobs.length;
            if (queued === 0) throw err;
            throw new Error(
              `Queued ${queued} video${queued === 1 ? "" : "s"}, then stopped: ${describeError(err)}`
            );
          });
        // Shown batch by batch: a later one may fail.
        setJobs((prev) => {
          const ids = new Set(part.jobs.map((j) => j.id));
          return [...part.jobs, ...prev.filter((j) => !ids.has(j.id))];
        });
        expectOnDevice(part.jobs);
        total.jobs.push(...part.jobs);
        total.skipped += part.skipped;
        total.skips.push(...part.skips);
        total.cancelled = part.cancelled;
        if (part.cancelled) break;
      }
      return total;
    },
    onSettled: () => syncQueue(),
  });

  const { mutateAsync: retryAsync } = useMutation({
    mutationFn: (v: { jobId: number; overrides: SubmitOverrides }) =>
      api.retryJob(v.jobId, {
        title_override: v.overrides.title?.trim() || undefined,
        channel_override: v.overrides.channel?.trim() || undefined,
        notes_pending: v.overrides.notes?.trim() || undefined,
      }),
    onMutate: ({ jobId, overrides }) => {
      toastedErrors.current.delete(jobId);
      toastedCancelled.current.delete(jobId);
      setProgress((prev) => ({
        ...prev,
        [jobId]: {
          status: "queued",
          progress: 0,
          title: overrides.title?.trim() || prev[jobId]?.title,
          channel: overrides.channel?.trim() || prev[jobId]?.channel,
          destination: overrides.destination ?? prev[jobId]?.destination,
        },
      }));
    },
    onSuccess: (job) => {
      setJobs((prev) => prev.map((j) => (j.id === job.id ? job : j)));
      expectOnDevice([job]);
      syncQueue();
    },
    onError: (_err, { jobId }) => {
      setProgress((prev) => {
        const next = { ...prev };
        delete next[jobId];
        return next;
      });
      refreshJob(jobId);
    },
  });

  const { mutateAsync: qualityAsync } = useMutation({
    mutationFn: (v: { jobId: number; preset: string }) =>
      api.changeJobQuality(v.jobId, v.preset),
    onMutate: ({ jobId, preset }) => {
      restartingJobs.current.add(jobId);
      setJobs((prev) =>
        prev.map((j) =>
          j.id === jobId
            ? {
                ...j,
                quality_preset: preset,
                progress: 0,
                status: j.status === "downloading" ? "queued" : j.status,
              }
            : j
        )
      );
      setProgress((prev) => ({
        ...prev,
        [jobId]: { ...prev[jobId], status: "queued", progress: 0 },
      }));
    },
    onSuccess: (job) => {
      setJobs((prev) => prev.map((j) => (j.id === job.id ? job : j)));
      syncQueue();
    },
    onError: (_err, { jobId }) => {
      restartingJobs.current.delete(jobId);
      refreshJob(jobId);
    },
    onSettled: (_job, _err, { jobId }) => {
      // Late events of the superseded attempt are ignored for a while.
      window.setTimeout(() => restartingJobs.current.delete(jobId), 10000);
    },
  });

  const { mutateAsync: overridesAsync } = useMutation({
    mutationFn: (v: {
      jobId: number;
      overrides: SubmitOverrides & { notes?: string };
    }) =>
      api.updateJob(v.jobId, {
        title_override: v.overrides.title?.trim() || undefined,
        channel_override: v.overrides.channel?.trim() || undefined,
        notes_pending: v.overrides.notes?.trim() || undefined,
      }),
    onSuccess: (updated, { jobId }) =>
      setJobs((prev) => prev.map((j) => (j.id === jobId ? updated : j))),
  });

  // The remaining actions have no caller that reports a failure, so their
  // mutations do (and the wrapper below resolves instead of throwing).
  const { mutateAsync: cancelAsync } = useMutation({
    mutationFn: (jobId: number) => api.cancelJob(jobId),
    onMutate: (jobId) => {
      setProgress((prev) => ({
        ...prev,
        [jobId]: { status: "cancelled", error: "Cancelled", progress: 0 },
      }));
    },
    onSuccess: (updated, jobId) => {
      setJobs((prev) => prev.map((j) => (j.id === jobId ? updated : j)));
      syncQueue();
    },
    onError: (err, jobId) => {
      setProgress((prev) => {
        const next = { ...prev };
        delete next[jobId];
        return next;
      });
      refreshJob(jobId);
      showError(`Could not cancel the download: ${describeError(err)}`);
    },
  });

  const { mutateAsync: dismissAsync } = useMutation({
    mutationFn: (jobId: number) => api.dismissJob(jobId),
    onSuccess: (_void, jobId) => {
      setJobs((prev) => prev.filter((j) => j.id !== jobId));
      setProgress((prev) => {
        const next = { ...prev };
        delete next[jobId];
        return next;
      });
    },
    onError: (err) =>
      showError(`Could not remove the download: ${describeError(err)}`),
  });

  const { mutateAsync: dismissFinishedAsync } = useMutation({
    mutationFn: (everyone: boolean) => api.dismissFinished(everyone),
    onSuccess: () => {
      // The server knows whose is whose.
      rereadJobs();
      setProgress((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(next)) {
          const id = Number(key);
          const ev = next[id];
          if (ev && TERMINAL.has(ev.status)) delete next[id];
        }
        return next;
      });
    },
    onError: (err) =>
      showError(`Could not clear finished downloads: ${describeError(err)}`),
  });

  const { mutateAsync: cancelWaitingAsync } = useMutation({
    mutationFn: () => api.cancelWaiting(),
    onSuccess: ({ cancelled }) =>
      showToast(
        cancelled === 0
          ? "None of the waiting downloads are yours"
          : `Cancelled ${cancelled.toLocaleString("en-US")} download${cancelled === 1 ? "" : "s"}`
      ),
    onError: (err) =>
      showError(`Could not cancel the downloads: ${describeError(err)}`),
    onSettled: () => {
      rereadJobs();
      syncQueue();
    },
  });

  const { mutateAsync: waitingQualityAsync } = useMutation({
    mutationFn: (preset: string) => api.changeWaitingQuality(preset),
    onSuccess: ({ changed }) =>
      showToast(
        `Changed the resolution of ${changed.toLocaleString("en-US")} download${changed === 1 ? "" : "s"}`
      ),
    onError: (err) =>
      showError(`Could not change the resolution: ${describeError(err)}`),
    onSettled: () => rereadJobs(),
  });

  const { mutateAsync: moveAsync } = useMutation({
    mutationFn: (v: { jobId: number; afterId: number | null }) =>
      api.moveJob(v.jobId, v.afterId),
    // One at a time: each move is relative to the ones before it.
    mutationKey: MOVE_JOB_KEY,
    scope: { id: "move-download" },
    onMutate: async ({ jobId, afterId }) => {
      // A list read before the move would put the old order back.
      await queryClient.cancelQueries({ queryKey: queryKeys.downloads.jobs });
      setJobs((prev) => moveInQueue(prev, jobId, afterId));
    },
    onError: (err) =>
      showError(`Could not move the download: ${describeError(err)}`),
    onSettled: () => {
      // Moves by other people are not pushed: read the order once this was the
      // last one waiting.
      if (queryClient.isMutating({ mutationKey: MOVE_JOB_KEY }) === 1) {
        rereadJobs();
      }
    },
  });

  const { mutateAsync: queueAsync } = useMutation({
    mutationFn: (action: "pause" | "resume") =>
      action === "pause" ? api.pauseQueue() : api.resumeQueue(),
    onSuccess: (status) => {
      queryClient.setQueryData<DownloadQueueStatus>(
        queryKeys.downloads.queue,
        status
      );
      refreshJobs();
    },
    onError: (err) =>
      showError(`Could not change the download queue: ${describeError(err)}`),
  });

  const submitDownload = useCallback(
    (url: string, preset: string, overrides: SubmitOverrides) =>
      submitAsync({ url, preset, overrides }),
    [submitAsync]
  );
  const submitBulkDownloads = useCallback(
    (
      urls: string[],
      preset: string,
      overrides: Pick<SubmitOverrides, "destination"> = {}
    ) =>
      bulkAsync({
        urls,
        preset,
        destination: overrides.destination,
      }),
    [bulkAsync]
  );
  const retryJob = useCallback(
    (jobId: number, overrides: SubmitOverrides = {}) =>
      retryAsync({ jobId, overrides }),
    [retryAsync]
  );
  const changeJobQuality = useCallback(
    (jobId: number, preset: string) => qualityAsync({ jobId, preset }),
    [qualityAsync]
  );
  const updateJobOverrides = useCallback(
    async (jobId: number, overrides: SubmitOverrides & { notes?: string }) => {
      await overridesAsync({ jobId, overrides });
    },
    [overridesAsync]
  );
  const cancelJob = useCallback(
    (jobId: number) => cancelAsync(jobId).then(noop, noop),
    [cancelAsync]
  );
  const changeWaitingQuality = useCallback(
    (preset: string) => waitingQualityAsync(preset).then(noop, noop),
    [waitingQualityAsync]
  );
  const cancelWaiting = useCallback(
    () => cancelWaitingAsync().then(noop, noop),
    [cancelWaitingAsync]
  );
  const moveJob = useCallback(
    (jobId: number, afterId: number | null) =>
      moveAsync({ jobId, afterId }).then(noop, noop),
    [moveAsync]
  );
  const dismissJob = useCallback(
    (jobId: number) => dismissAsync(jobId).then(noop, noop),
    [dismissAsync]
  );
  const dismissFinishedJobs = useCallback(
    (everyone = false) => dismissFinishedAsync(everyone).catch(() => null),
    [dismissFinishedAsync]
  );
  const pauseQueue = useCallback(
    () => queueAsync("pause").then(noop, noop),
    [queueAsync]
  );
  const resumeQueue = useCallback(
    () => queueAsync("resume").then(noop, noop),
    [queueAsync]
  );

  const onJobCompleted = useCallback(
    (cb: (videoId: number | null, event?: ProgressEvent) => void) => {
      completionListeners.current.add(cb);
      return () => completionListeners.current.delete(cb);
    },
    []
  );

  const activeCount = jobs.filter((j) => isActiveJob(j, progress[j.id])).length;
  const runningPercent = runningDownloadsPercent(jobs, progress);
  const queueHeldReason =
    jobs
      .map((j) =>
        heldReasonFor(
          jobStatus(j, progress[j.id]),
          j.paused,
          progress[j.id]?.held_reason,
          j.held_reason
        )
      )
      .find((reason) => reason !== null) ?? null;

  // Memoized so an SSE tick for one job doesn't re-render every useDownloads() consumer.
  const value: DownloadContextValue = useMemo(
    () => ({
      jobs,
      progress,
      activeCount,
      runningPercent,
      queuePaused,
      queueHeldReason,
      submitDownload,
      submitBulkDownloads,
      retryJob,
      changeJobQuality,
      updateJobOverrides,
      cancelJob,
      moveJob,
      cancelWaiting,
      changeWaitingQuality,
      dismissJob,
      dismissFinishedJobs,
      pauseQueue,
      resumeQueue,
      refreshJobs,
      onJobCompleted,
    }),
    [
      jobs,
      progress,
      activeCount,
      runningPercent,
      queuePaused,
      queueHeldReason,
      submitDownload,
      submitBulkDownloads,
      retryJob,
      changeJobQuality,
      updateJobOverrides,
      cancelJob,
      moveJob,
      cancelWaiting,
      changeWaitingQuality,
      dismissJob,
      dismissFinishedJobs,
      pauseQueue,
      resumeQueue,
      refreshJobs,
      onJobCompleted,
    ]
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <p aria-live="polite" className="sr-only">
        {announcement}
      </p>
    </Ctx.Provider>
  );
}

export function useDownloads(): DownloadContextValue {
  const ctx = useContext(Ctx);
  if (!ctx)
    throw new Error("useDownloads must be used within DownloadProvider");
  return ctx;
}

export { isActiveJob, jobStatus };
