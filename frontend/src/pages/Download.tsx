import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError, api } from "../api";
import {
  useDownloads,
  isActiveJob,
  jobStatus,
} from "../context/DownloadContext";
import { useConfirm } from "../context/ConfirmContext";
import { LARGE_IMPORT, largeImportConfirm } from "../largeImport";
import ChannelPicker from "../components/ChannelPicker";
import Collapse from "../components/Collapse";
import DownloadJobCard from "../components/DownloadJobCard";
import LoadingIndicator from "../components/LoadingIndicator";
import NewUploadsOption from "../components/NewUploadsOption";
import SendLinksHelp from "../components/SendLinksHelp";
import RewatchedSuggestions from "../components/takeout/RewatchedSuggestions";
import ThemedSelect from "../components/ThemedSelect";
import { useAuth } from "../context/AuthContext";
import { useSettings } from "../hooks/useSettings";
import { useToast } from "../context/ToastContext";
import { queueRank } from "../queueOrder";
import { sharedUrlFromParams } from "../shareTarget";
import {
  canRetryLookup,
  downloadErrorHint,
  downloadErrorLabel,
} from "../downloadErrors";
import {
  formatApproxSize,
  defaultPresetFor,
  mergePinnedPreset,
  NEW_UPLOADS_PRESET,
  PRESET_ORDER,
  presetOptionLabel,
} from "../presets";
import type {
  ChannelStat,
  DownloadBulkSkip,
  DownloadDestination,
  DownloadJob,
  DownloadPreview,
  PlaylistPreviewEntry,
} from "../types";
import {
  clipboardEventToText,
  clipboardReadAvailable,
  clipboardTextToUrl,
  execPasteInto,
  insecureClipboardHint,
  isYoutubeChannelLink,
  isYoutubePlaylistOnlyUrl,
  parseDownloadUrlList,
  pasteTextFromButtonClick,
  readClipboardText,
  shouldCapturePagePaste,
} from "../clipboard";

import { getItem, setItem } from "../storage";
import PlaylistEntryList from "./download/PlaylistEntryList";
import PlaylistModePicker, {
  type PlaylistMode,
} from "./download/PlaylistModePicker";
import { useFollows, useSubscribe } from "../queries/follows";
import { queryKeys } from "../queries/keys";
import { Toggle } from "./settings/ui";
import { followOf, normalizeChannelUrl } from "../utils/followUrl";
import { toastBulkSkips } from "./download/skips";
import UpNext, { UP_NEXT_FOLD, UP_NEXT_TOGGLE_ID } from "./download/UpNext";
import { ChevronIcon } from "../components/icons";
import { button } from "../components/buttons";
import { deviceDetail } from "../components/download/devicePlace";
import PlaceChoice from "../components/download/PlaceChoice";
import { useLibraryDetail } from "../components/download/useLibraryDetail";
import { DevicePlaceIcon, LibraryPlaceIcon } from "../components/downloadIcons";
import { useOfflineDownloads } from "../offline/hooks";
import RollingNumber from "../components/RollingNumber";

/** A size takes one lookup per video: only a short list is worth that. */
const MAX_SIZED = 20;
const ACTIVE_COLLAPSE_KEY = "horde.downloads.active-collapsed";

export default function Download() {
  const { showToast } = useToast();
  const confirm = useConfirm();
  const libraryDetail = useLibraryDetail();
  const offlineUnsupported = useOfflineDownloads().unsupported;
  // Pausing the queue stops everyone's downloads: an administrator's call.
  const { can, isAdmin } = useAuth();
  const {
    jobs,
    progress,
    activeCount,
    queuePaused,
    queueHeldReason,
    submitDownload,
    submitBulkDownloads,
    pauseQueue,
    resumeQueue,
    dismissFinishedJobs,
    refreshJobs,
  } = useDownloads();

  const [url, setUrl] = useState("");
  const location = useLocation();
  const navigate = useNavigate();

  // A link sent from the share sheet, the bookmarklet or an iOS Shortcut
  // (`/download?url=...`): fill the field so the usual link lookup runs, but
  // never queue it; that stays the user's click. Then drop the parameters so
  // a reload does not redo it.
  useEffect(() => {
    if (!location.search) return;
    const shared = sharedUrlFromParams(new URLSearchParams(location.search));
    if (shared) setUrl(shared);
    navigate(location.pathname, { replace: true });
  }, [location.pathname, location.search, navigate]);
  const [pasteHint, setPasteHint] = useState("");
  const urlInputRef = useRef<HTMLInputElement>(null);
  // On an http:// LAN origin the Clipboard API is missing and a Paste button
  // could not read anything (only Ctrl+V works), so it is not shown there.
  const canReadClipboard = clipboardReadAvailable();
  const [settings] = useSettings();
  // The quality the user picked for this link; null means their default
  // (Settings → Library), read live so it also applies once settings load.
  const [pickedPreset, setPickedPreset] = useState<string | null>(null);
  const [destination, setDestination] =
    useState<DownloadDestination>("library");
  const [allPresets, setAllPresets] = useState<string[]>([...PRESET_ORDER]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [preview, setPreview] = useState<DownloadPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<{
    message: string;
    kind?: string;
    canRetry: boolean;
  } | null>(null);
  /** Read the link again after it could not be read. */
  const [attempt, setAttempt] = useState(0);

  const [title, setTitle] = useState("");
  /** The title filled in from the link, as opposed to one that was typed. */
  const readTitleRef = useRef("");
  const [channel, setChannel] = useState("");
  const [channels, setChannels] = useState<ChannelStat[]>([]);

  const [importMessage, setImportMessage] = useState<string | null>(null);
  const [importedPlaylist, setImportedPlaylist] = useState<{
    id: number;
    name: string;
  } | null>(null);

  const [playlistEntries, setPlaylistEntries] = useState<
    PlaylistPreviewEntry[]
  >([]);
  const [playlistName, setPlaylistName] = useState("");
  /** The ticked videos of a list: all of them, until some are unticked. */
  const [tickedUrls, setTickedUrls] = useState<Set<string>>(new Set());
  const [tickedByHand, setTickedByHand] = useState(false);
  const [playlistSizes, setPlaylistSizes] = useState<
    Record<string, Record<string, number>>
  >({});
  const [loadingPlaylist, setLoadingPlaylist] = useState(false);
  const [playlistError, setPlaylistError] = useState<{
    message: string;
    canRetry: boolean;
  } | null>(null);
  const [pickedMode, setPickedMode] = useState<PlaylistMode>("import");
  /** Of a pasted channel: subscribe to it. */
  const [subscribeToo, setSubscribeToo] = useState(false);
  /** Of a pasted channel: have its new uploads downloaded (for everyone). */
  const [newUploads, setNewUploads] = useState(false);
  const [uploadsPreset, setUploadsPreset] = useState(NEW_UPLOADS_PRESET);
  const keepUp = subscribeToo || newUploads;
  const { subscribeAndDownload, downloadNewUploads } = useSubscribe();

  /** Waiting downloads opened from the Up next list into full cards. */
  const [openedJobs, setOpenedJobs] = useState<Set<number>>(new Set());
  const [focusJob, setFocusJob] = useState<number | null>(null);

  const [activeCollapsed, setActiveCollapsed] = useState(
    () => getItem(ACTIVE_COLLAPSE_KEY) === "true"
  );
  const [activeSectionVisible, setActiveSectionVisible] = useState(
    () => activeCount > 0
  );
  const [activeSectionEntered, setActiveSectionEntered] = useState(
    () => activeCount > 0
  );

  useEffect(() => {
    if (activeCount > 0) {
      setActiveSectionVisible(true);
      const id = requestAnimationFrame(() => {
        requestAnimationFrame(() => setActiveSectionEntered(true));
      });
      return () => cancelAnimationFrame(id);
    }
    setActiveSectionEntered(false);
    const t = window.setTimeout(() => setActiveSectionVisible(false), 320);
    return () => window.clearTimeout(t);
  }, [activeCount]);

  useEffect(() => {
    if (activeCount > 0 && activeCollapsed) {
      setActiveCollapsed(false);
    }
  }, [activeCount]); // eslint-disable-line react-hooks/exhaustive-deps -- expand when downloads become active; the user can collapse again without it re-opening

  const toggleActiveCollapsed = () => {
    setActiveCollapsed((v) => {
      const next = !v;
      setItem(ACTIVE_COLLAPSE_KEY, String(next));
      return next;
    });
  };

  useEffect(() => {
    api
      .listPresets()
      .then(setAllPresets)
      .catch(() => undefined);
    api
      .listChannels()
      .then(setChannels)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    setPickedMode("import");
    setSubscribeToo(false);
    setNewUploads(false);
    setUploadsPreset(NEW_UPLOADS_PRESET);
    // A title read from the last link does not belong to this one.
    const lastRead = readTitleRef.current;
    readTitleRef.current = "";
    if (lastRead) setTitle((typed) => (typed === lastRead ? "" : typed));
    const urls = parseDownloadUrlList(url);
    if (urls.length > 1) {
      setPreview(null);
      setPreviewError(null);
      setPreviewing(false);
      return;
    }
    const trimmed = urls[0] ?? url.trim();
    if (!trimmed) {
      setPreview(null);
      setPreviewError(null);
      setPickedPreset(null);
      return;
    }
    // A channel can take a minute to read: ignore it once the link has changed.
    let stale = false;
    setPreviewing(true);
    const id = setTimeout(() => {
      api
        .previewDownload(trimmed)
        .then((p) => {
          if (stale) return;
          setPreview(p);
          setPreviewError(null);
          readTitleRef.current = p.title ?? "";
          setTitle(readTitleRef.current);
          // Leave channel empty so the picker stays on "Auto-detected".
        })
        .catch((err: unknown) => {
          if (stale) return;
          setPreview(null);
          setPreviewError({
            message: err instanceof Error ? err.message : "Could not read link",
            kind: err instanceof ApiError ? err.errorKind : undefined,
            canRetry: canRetryLookup(err),
          });
        })
        .finally(() => {
          if (!stale) setPreviewing(false);
        });
    }, 600);
    return () => {
      stale = true;
      clearTimeout(id);
      setPreviewing(false);
    };
  }, [url, attempt]);

  useEffect(() => {
    const trimmed = url.trim();
    setPlaylistError(null);
    if (!trimmed || !preview?.is_playlist) {
      setPlaylistEntries([]);
      setPlaylistName("");
      setTickedUrls(new Set());
      setPlaylistSizes({});
      return;
    }
    let stale = false;
    setLoadingPlaylist(true);
    api
      .previewPlaylist(trimmed, () => stale)
      .then((data) => {
        if (stale) return;
        setPlaylistEntries(data.entries);
        setPlaylistName(data.title ?? "");
        setTickedUrls(new Set(data.entries.map((e) => e.url)));
        setTickedByHand(false);
      })
      .catch((err: unknown) => {
        if (stale) return;
        setPlaylistError({
          message:
            err instanceof Error ? err.message : "Could not read this list",
          canRetry: canRetryLookup(err),
        });
        setPlaylistEntries([]);
        setTickedUrls(new Set());
      })
      .finally(() => {
        if (!stale) setLoadingPlaylist(false);
      });
    return () => {
      stale = true;
      setLoadingPlaylist(false);
    };
  }, [url, attempt, preview?.is_playlist]);

  useEffect(() => {
    if (
      !preview?.is_playlist ||
      playlistEntries.length === 0 ||
      playlistEntries.length > MAX_SIZED
    ) {
      setPlaylistSizes({});
      return;
    }
    let cancelled = false;
    api
      .estimatePlaylistSizes(playlistEntries.map((e) => e.url))
      .then((result) => {
        if (!cancelled) setPlaylistSizes(result.sizes);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [preview?.is_playlist, playlistEntries]);

  const urlList = useMemo(() => parseDownloadUrlList(url), [url]);
  const isBulkList = urlList.length > 1;

  const metadataLoaded =
    !isBulkList &&
    preview != null &&
    !preview.is_playlist &&
    preview.available_presets.length > 0;

  // Once the video's formats are known, an explicit "Best available" shows as
  // its top tier, and the default maps onto a tier the video offers.
  const preset = !metadataLoaded
    ? (pickedPreset ?? settings.defaultDownloadPreset)
    : pickedPreset === null
      ? defaultPresetFor(
          settings.defaultDownloadPreset,
          preview.available_presets
        )
      : pickedPreset === "best"
        ? preview.available_presets[0]!
        : pickedPreset;

  const qualityOptions = useMemo(() => {
    if (!metadataLoaded) return allPresets;
    return mergePinnedPreset(preview!.available_presets, preset);
  }, [metadataLoaded, preview, preset, allPresets]);

  const isPlaylist = !isBulkList && (preview?.is_playlist ?? false);
  const isChannel = isPlaylist && isYoutubeChannelLink(urlList[0] ?? "");
  // Somebody who turns a switch on wants the channel, not a thousand old
  // videos that nobody ticked: those count once picked by hand.
  const selectedUrls = useMemo(
    () =>
      isChannel && keepUp && !tickedByHand ? new Set<string>() : tickedUrls,
    [isChannel, keepUp, tickedByHand, tickedUrls]
  );
  // A channel's videos are in the library under the channel already.
  const playlistMode = isChannel ? "videos" : pickedMode;
  // The quality under a list is for its ticked videos: none, no quality. While
  // the list is read they are about to come ticked.
  const nothingTicked =
    isPlaylist &&
    playlistMode !== "subscribe" &&
    selectedUrls.size === 0 &&
    (keepUp || !loadingPlaylist);
  const qualityTitle = !isPlaylist
    ? "Quality"
    : playlistMode === "subscribe"
      ? "Max resolution for all videos"
      : "Max resolution for selected videos";
  const channelUrl = preview?.channel_url ?? urlList[0] ?? "";
  const channelName = preview?.channel ?? preview?.title ?? "this channel";
  const { follows, isFetched: followsRead } = useFollows(isChannel);
  const alreadyFollowed =
    isChannel &&
    !!followOf(follows, normalizeChannelUrl(channelUrl) ?? "", channelName);
  const autodownload = useQuery({
    queryKey: queryKeys.channels.autodownload(channelUrl),
    queryFn: () => api.getChannelAutodownload({ url: channelUrl }),
    enabled: isChannel,
  }).data;
  // Never one download (#277): its videos are listed for import once it is read.
  const awaitingPlaylist =
    !isPlaylist && !isBulkList && isYoutubePlaylistOnlyUrl(urlList[0] ?? "");
  const toDevice = !isPlaylist && destination === "device";
  const presetSizes = preview?.preset_sizes;
  const selectedPresetSize = presetSizes?.[preset];

  useEffect(() => {
    if (isPlaylist && destination === "device") {
      setDestination("library");
    }
  }, [isPlaylist, destination]);

  const downloadButtonLabel = useMemo(() => {
    if (submitting) return "Starting…";
    if (isBulkList) {
      const n = urlList.length;
      return `Download ${n} video${n === 1 ? "" : "s"}`;
    }
    const approx = formatApproxSize(selectedPresetSize);
    if (toDevice) {
      return approx
        ? `Download to this device (${approx})`
        : "Download to this device";
    }
    return approx ? `Download (${approx})` : "Download";
  }, [submitting, selectedPresetSize, toDevice, isBulkList, urlList.length]);

  const playlistTotalSize = useMemo(() => {
    if (!isPlaylist || selectedUrls.size === 0) return undefined;
    let total = 0;
    let any = false;
    for (const entryUrl of selectedUrls) {
      const bytes = playlistSizes[entryUrl]?.[preset];
      if (bytes) {
        total += bytes;
        any = true;
      }
    }
    return any ? total : undefined;
  }, [isPlaylist, selectedUrls, playlistSizes, preset]);

  const importButtonLabel = useMemo(() => {
    if (submitting) return "Starting…";
    if (keepUp && selectedUrls.size === 0) {
      return subscribeToo ? "Subscribe" : "Download new uploads";
    }
    if (playlistMode === "subscribe") {
      const count = playlistEntries.length;
      const base =
        count === 0
          ? "Subscribe"
          : `Subscribe (${count} video${count === 1 ? "" : "s"})`;
      return base;
    }
    const count = selectedUrls.size;
    const approx = formatApproxSize(playlistTotalSize);
    const base =
      count === 0
        ? "Download videos"
        : `Download ${count} video${count === 1 ? "" : "s"}${
            subscribeToo ? " and subscribe" : ""
          }`;
    return approx ? `${base} (${approx})` : base;
  }, [
    submitting,
    keepUp,
    subscribeToo,
    playlistMode,
    playlistEntries.length,
    selectedUrls.size,
    playlistTotalSize,
  ]);

  const allPlaylistSelected =
    playlistEntries.length > 0 && selectedUrls.size === playlistEntries.length;

  const tick = (urls: Set<string>) => {
    setTickedUrls(urls);
    setTickedByHand(true);
  };

  const togglePlaylistEntry = (entryUrl: string) => {
    const next = new Set(selectedUrls);
    if (next.has(entryUrl)) next.delete(entryUrl);
    else next.add(entryUrl);
    tick(next);
  };

  const toggleAllPlaylistEntries = () =>
    tick(new Set(allPlaylistSelected ? [] : playlistEntries.map((e) => e.url)));

  const applyClipboardText = useCallback((text: string) => {
    const urls = parseDownloadUrlList(text);
    if (urls.length > 1) {
      setUrl(urls.join(", "));
      return true;
    }
    const next = urls[0] || clipboardTextToUrl(text);
    if (!next) return false;
    setUrl(next);
    return true;
  }, []);

  // Native paste always carries the clipboard (including http://LAN). Don't
  // steal it from other fields; do take it from the page or the Paste button.
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if (!shouldCapturePagePaste(e.target, urlInputRef.current)) return;
      const next = parseDownloadUrlList(clipboardEventToText(e.clipboardData));
      if (next.length === 0) return;
      e.preventDefault();
      setPasteHint("");
      setUrl(next.length > 1 ? next.join(", ") : next[0]!);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, []);

  const { activeJobs, recentJobs } = useMemo(() => {
    const active: typeof jobs = [];
    const recent: typeof jobs = [];
    for (const job of jobs) {
      if (isActiveJob(job, progress[job.id])) {
        active.push(job);
      } else {
        recent.push(job);
      }
    }
    // What is running first, then in the order the queue takes them.
    const waits = (job: DownloadJob) =>
      Number(jobStatus(job, progress[job.id]) === "queued");
    active.sort((a, b) => waits(a) - waits(b) || queueRank(a) - queueRank(b));
    return { activeJobs: active, recentJobs: recent };
  }, [jobs, progress]);

  // A long queue keeps cards for what is running and for the waiting ones
  // opened from the list; the rest fold away. An opened card stays in this one
  // list when its download starts, so what is being typed in it is not lost.
  const isWaiting = (job: DownloadJob) =>
    jobStatus(job, progress[job.id]) === "queued";
  const waitingJobs = activeJobs.filter(isWaiting);
  const foldWaiting = waitingJobs.length > UP_NEXT_FOLD;
  const cardJobs = foldWaiting
    ? activeJobs.filter((job) => openedJobs.has(job.id) || !isWaiting(job))
    : activeJobs;

  const openJob = useCallback((id: number) => {
    setOpenedJobs((prev) => new Set(prev).add(id));
    setFocusJob(id);
  }, []);
  const clearFinished = async () => {
    const result = await dismissFinishedJobs();
    if (!result) return;
    if (result.others > 0) {
      const n = result.others;
      const ok = await confirm({
        title: "Clear other people’s downloads too?",
        body: `${n} finished download${n === 1 ? "" : "s"} of other people ${
          n === 1 ? "is" : "are"
        } still in the list. This takes ${
          n === 1 ? "it" : "them"
        } off everybody’s list. Videos in the library stay, but a file that somebody’s device has not saved yet is deleted.`,
        confirmLabel: "Clear for everybody",
        cancelLabel: "Keep them",
        danger: true,
      });
      if (ok) await dismissFinishedJobs(true);
    } else if (!isAdmin && result.cleared === 0) {
      showToast("None of these downloads are yours");
    }
  };

  const closeJob = (id: number) => {
    document.getElementById(UP_NEXT_TOGGLE_ID)?.focus();
    setOpenedJobs((prev) => new Set([...prev].filter((other) => other !== id)));
  };
  useEffect(() => {
    if (focusJob === null) return;
    document.getElementById(`download-${focusJob}`)?.focus();
    setFocusJob(null);
  }, [focusJob]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const urls = parseDownloadUrlList(url);
    if (urls.length === 0) return;
    setSubmitting(true);
    setError(null);
    try {
      if (urls.length > 1) {
        const toSend: string[] = [];
        const localSkips: DownloadBulkSkip[] = [];
        for (const item of urls) {
          if (isYoutubePlaylistOnlyUrl(item)) {
            localSkips.push({ url: item, reason: "playlist" });
            continue;
          }
          toSend.push(item);
        }
        toastBulkSkips(localSkips, showToast);
        if (toSend.length === 0) return;
        const result = await submitBulkDownloads(toSend, preset, {
          destination: toDevice ? "device" : "library",
        });
        toastBulkSkips(result.skips, showToast);
      } else {
        const detectedTitle = (preview?.title ?? "").trim();
        const detectedChannel = (preview?.channel ?? "").trim();
        const t = title.trim();
        const c = channel.trim();
        await submitDownload(urls[0]!, preset, {
          title: t && t !== detectedTitle ? t : undefined,
          channel: toDevice || !c || c === detectedChannel ? undefined : c,
          destination: toDevice ? "device" : "library",
        });
      }
      setUrl("");
      setPreview(null);
      setPreviewError(null);
      setTitle("");
      setChannel("");
      setDestination("library");
    } catch (err) {
      if (err instanceof ApiError && err.code) {
        setError(null);
      } else {
        setError(err instanceof Error ? err.message : "Download failed");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const importAll = async () => {
    const selected = [...selectedUrls];
    if (!url.trim()) return;
    if (playlistMode !== "subscribe" && selected.length === 0 && !keepUp) {
      return;
    }
    const count =
      playlistMode === "subscribe" ? playlistEntries.length : selected.length;
    if (count > LARGE_IMPORT && !(await confirm(largeImportConfirm(count)))) {
      return;
    }
    setSubmitting(true);
    setError(null);
    setImportMessage(null);
    setImportedPlaylist(null);
    try {
      if (keepUp) {
        if (subscribeToo) {
          await subscribeAndDownload(channelUrl, channelName, {
            indexAsk: true,
            preset: newUploads ? uploadsPreset : null,
          });
        } else {
          await downloadNewUploads(channelUrl, channelName, uploadsPreset);
        }
        // Done, should the downloads fail and be tried again.
        setSubscribeToo(false);
        setNewUploads(false);
        if (selected.length === 0) {
          setUrl("");
          setPreview(null);
          return;
        }
      }
      if (playlistMode === "videos") {
        const result = await submitBulkDownloads(selected, preset);
        refreshJobs();
        const queued = result.jobs.length;
        const skipped = result.skipped;
        const parts = [
          queued
            ? `Queued ${queued} video${queued === 1 ? "" : "s"}`
            : "No new downloads",
        ];
        if (skipped) {
          parts.push(`${skipped} skipped`);
        }
        setImportMessage(`${parts.join(" — ")}.`);
        toastBulkSkips(result.skips, showToast);
        setUrl("");
        setPreview(null);
        setPreviewError(null);
        setPlaylistEntries([]);
        setTickedUrls(new Set());
        setPlaylistName("");
        setPickedMode("import");
        return;
      }
      const created = await api.importPlaylist(url.trim(), preset, {
        name: playlistName.trim() || undefined,
        entries: playlistMode === "subscribe" ? undefined : selected,
        subscribe: playlistMode === "subscribe",
      });
      setImportedPlaylist({ id: created.id, name: created.name });
      setImportMessage(
        playlistMode === "subscribe"
          ? `Subscribed to "${created.name}" — new videos will download automatically.`
          : `Downloading "${created.name}" — videos will appear in your library as they finish.`
      );
      setUrl("");
      setPreview(null);
      setPreviewError(null);
      setPlaylistEntries([]);
      setTickedUrls(new Set());
      setPlaylistName("");
      setPickedMode("import");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="mb-6 text-2xl font-bold text-gray-100">Download</h1>

      <form
        onSubmit={submit}
        className="ui-panel space-y-4 rounded-xl bg-ink-900 p-6 ring-1 ring-ink-700"
      >
        <div>
          <SendLinksHelp>
            <label
              htmlFor="download-url"
              className="text-sm font-medium text-gray-300"
            >
              Video URL
            </label>
          </SendLinksHelp>
          <div className="flex gap-2">
            <input
              id="download-url"
              ref={urlInputRef}
              value={url}
              onChange={(e) => {
                setPasteHint("");
                setUrl(e.target.value);
              }}
              onPaste={(e) => {
                // This one-line box would drop the breaks between links.
                const text = clipboardEventToText(e.clipboardData);
                if (parseDownloadUrlList(text).length < 2) return;
                e.preventDefault();
                applyClipboardText(text);
              }}
              placeholder="YouTube link, playlist, channel, etc. (accepts comma-separated links)"
              className="min-w-0 flex-1 rounded-lg border border-ink-700 bg-ink-950 px-4 py-2.5 text-sm text-gray-100 placeholder-muted outline-hidden focus:border-accent"
            />
            {canReadClipboard && (
              <button
                type="button"
                onClick={async () => {
                  const before = urlInputRef.current?.value ?? "";
                  let filledFromField = false;
                  const text = await pasteTextFromButtonClick({
                    clipboardReadAvailable: canReadClipboard,
                    readClipboard: readClipboardText,
                    execPaste: () => {
                      const el = urlInputRef.current;
                      const ok = execPasteInto(el);
                      // execCommand can fill a controlled input without onChange.
                      if (el?.value && el.value !== before) {
                        filledFromField = applyClipboardText(el.value);
                      }
                      return ok;
                    },
                  });
                  if (applyClipboardText(text) || filledFromField) {
                    setPasteHint("");
                    return;
                  }
                  setPasteHint(
                    insecureClipboardHint(
                      typeof window !== "undefined" && window.isSecureContext
                    ) ||
                      "Couldn’t read the clipboard. Paste with Ctrl+V, ⌘V, or a long-press."
                  );
                }}
                className="ui-panel ui-interactive shrink-0 rounded-lg border border-ink-700 bg-ink-800 px-4 py-2.5 text-sm text-gray-300 ring-1 ring-ink-700 hover:border-accent hover:text-accent"
              >
                Paste
              </button>
            )}
          </div>
          <p className="mt-1 text-xs text-muted">
            <a
              href="https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md"
              target="_blank"
              rel="noreferrer"
              className="text-accent underline"
            >
              Supported sites
            </a>
          </p>
          {pasteHint && (
            <p className="mt-1 text-xs text-warning">{pasteHint}</p>
          )}
          {previewing && !isBulkList && (
            <p className="mt-1 text-xs text-muted">Reading link…</p>
          )}
          {!previewing && previewError && (
            <div
              role="alert"
              className="mt-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger"
            >
              <p className="font-medium">
                {downloadErrorLabel(previewError.kind)}
              </p>
              <p className="mt-0.5 text-xs text-danger">
                {previewError.message}
              </p>
              {downloadErrorHint(previewError.kind) && (
                <p className="mt-1 text-xs text-danger">
                  {downloadErrorHint(previewError.kind)}
                </p>
              )}
              {previewError.canRetry && (
                <button
                  type="button"
                  onClick={() => setAttempt((n) => n + 1)}
                  className={`${button("secondary", "xs")} mt-2`}
                >
                  Retry
                </button>
              )}
            </div>
          )}
        </div>

        <Collapse open={!isPlaylist && !isBulkList}>
          <div className={toDevice ? undefined : "space-y-4"}>
            <div>
              <label
                htmlFor="new-download-title"
                className="mb-1 block text-sm font-medium text-gray-300"
              >
                {toDevice ? "File name" : "Title"}
              </label>
              <input
                id="new-download-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Auto-detected"
                className="ui-interactive w-full rounded-lg border border-ink-700 bg-ink-950 px-4 py-2.5 text-sm text-gray-100 placeholder-muted outline-hidden focus:border-accent"
              />
            </div>
            <Collapse open={!toDevice}>
              <div>
                <span className="mb-1 block text-sm font-medium text-gray-300">
                  Channel
                </span>
                <ChannelPicker
                  value={channel}
                  onChange={setChannel}
                  channels={channels}
                  placeholder="Auto-detected"
                />
              </div>
            </Collapse>
          </div>
        </Collapse>

        <Collapse
          open={!!(preview && isPlaylist)}
          className={preview && isPlaylist ? undefined : "mb-0!"}
        >
          <div className="space-y-4 rounded-lg border border-ink-700 bg-ink-950/50 p-4">
            {isChannel ? (
              <>
                <p className="text-sm font-medium text-gray-300">
                  Videos from {channelName}
                </p>
                {(alreadyFollowed || autodownload?.enabled) && (
                  <div className="space-y-1 text-xs text-muted">
                    {alreadyFollowed && (
                      <p>You subscribe to this channel already.</p>
                    )}
                    {autodownload?.enabled && (
                      <p>New uploads of this channel are downloaded already.</p>
                    )}
                  </div>
                )}
                <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-gray-200 empty:hidden">
                  {followsRead &&
                    !alreadyFollowed &&
                    can("manage_subscriptions") && (
                      <label className="flex items-center gap-2.5">
                        <Toggle
                          checked={subscribeToo}
                          onChange={() => setSubscribeToo((v) => !v)}
                        />
                        Subscribe
                      </label>
                    )}
                  {autodownload && !autodownload.enabled && (
                    <NewUploadsOption
                      on={newUploads}
                      onToggle={() => setNewUploads((v) => !v)}
                      preset={uploadsPreset}
                      onPreset={setUploadsPreset}
                    />
                  )}
                </div>
              </>
            ) : (
              <PlaylistModePicker
                playlistMode={playlistMode}
                onChange={setPickedMode}
              />
            )}

            {playlistMode !== "videos" && (
              <div>
                <label
                  htmlFor="download-playlist-name"
                  className="mb-1 block text-sm font-medium text-gray-300"
                >
                  Playlist name
                </label>
                <input
                  id="download-playlist-name"
                  value={playlistName}
                  onChange={(e) => setPlaylistName(e.target.value)}
                  placeholder="Playlist name"
                  className="ui-interactive w-full rounded-lg border border-ink-700 bg-ink-950 px-4 py-2.5 text-sm text-gray-100 placeholder-muted outline-hidden focus:border-accent"
                />
              </div>
            )}

            {loadingPlaylist ? (
              <div className="py-4">
                <LoadingIndicator
                  label={isChannel ? "Loading channel" : "Loading playlist"}
                  className="py-2"
                />
                <p className="mt-2 text-center text-xs text-muted">
                  {isChannel
                    ? "Reading the channel’s videos. When it has thousands of them this can take a few minutes."
                    : "Reading the playlist. A very long one can take a few minutes."}
                </p>
              </div>
            ) : playlistEntries.length > 0 ? (
              <>
                <div className="flex items-center justify-between gap-3">
                  <p className="text-sm text-gray-300">
                    {playlistMode === "subscribe"
                      ? `${playlistEntries.length} video${
                          playlistEntries.length === 1 ? "" : "s"
                        } on this playlist`
                      : `${selectedUrls.size} of ${playlistEntries.length} selected`}
                  </p>
                  {playlistMode !== "subscribe" && (
                    <button
                      type="button"
                      onClick={toggleAllPlaylistEntries}
                      className="text-xs text-accent hover:underline"
                    >
                      {allPlaylistSelected ? "Deselect all" : "Select all"}
                    </button>
                  )}
                </div>
                <PlaylistEntryList
                  entries={playlistEntries}
                  playlistMode={playlistMode}
                  selectedUrls={selectedUrls}
                  onToggle={togglePlaylistEntry}
                  hideChannel={isChannel}
                />
              </>
            ) : (
              <div className="space-y-2">
                <p
                  className={`text-xs ${playlistError ? "text-danger" : "text-gray-400"}`}
                >
                  {playlistError?.message ?? "No videos found."}
                </p>
                {playlistError?.canRetry && (
                  <button
                    type="button"
                    onClick={() => setAttempt((n) => n + 1)}
                    className={button("secondary", "xs")}
                  >
                    Retry
                  </button>
                )}
              </div>
            )}
          </div>
        </Collapse>

        <Collapse
          open={!nothingTicked}
          className={nothingTicked ? "mb-0!" : undefined}
        >
          <div>
            <span className="mb-1 block text-sm font-medium text-gray-300">
              {qualityTitle}
            </span>
            <ThemedSelect
              aria-label={qualityTitle}
              value={preset}
              options={qualityOptions.map((p) => ({
                value: p,
                label: presetOptionLabel(
                  p,
                  metadataLoaded ? presetSizes : undefined
                ),
              }))}
              onChange={setPickedPreset}
              className="w-full"
              buttonClassName="w-full px-3 py-2.5"
            />
          </div>
        </Collapse>

        <Collapse open={!isPlaylist}>
          <div>
            <span className="mb-1 block text-sm font-medium text-gray-300">
              Destination
            </span>
            <PlaceChoice
              label="Destination"
              value={destination}
              onChange={setDestination}
              options={[
                {
                  id: "library",
                  name: "Library",
                  detail: libraryDetail,
                  icon: <LibraryPlaceIcon />,
                },
                {
                  id: "device",
                  name: "This device",
                  detail: deviceDetail(!offlineUnsupported),
                  icon: <DevicePlaceIcon />,
                },
              ]}
            />
            {toDevice && (
              <p className="mt-2 text-xs text-muted">
                The server fetches the file and sends it straight to this
                device; it is not added to the library.
              </p>
            )}
          </div>
        </Collapse>

        {isPlaylist ? (
          <button
            type="button"
            onClick={() => void importAll()}
            disabled={
              submitting ||
              !url.trim() ||
              (!keepUp &&
                (playlistEntries.length === 0 ||
                  (playlistMode !== "subscribe" && selectedUrls.size === 0)))
            }
            className={`${button("primary")} w-full`}
          >
            {importButtonLabel}
          </button>
        ) : (
          <button
            type="submit"
            disabled={submitting || !url.trim() || awaitingPlaylist}
            className={`${button("primary")} w-full`}
          >
            {submitting ? "Starting…" : downloadButtonLabel}
          </button>
        )}

        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        {importMessage && (
          <p className="text-sm text-accent">
            {importMessage}
            {importedPlaylist && (
              <>
                {" "}
                <Link
                  to={`/playlists?open=${importedPlaylist.id}`}
                  className="underline hover:text-accent-soft"
                >
                  Open playlist
                </Link>
              </>
            )}
          </p>
        )}
      </form>

      <RewatchedSuggestions />

      {activeSectionVisible && (
        <section
          className={`ui-panel mt-6 rounded-xl bg-accent/5 p-4 ring-1 ring-accent/40 transition-[opacity,translate] duration-300 ease-fluid ${
            activeSectionEntered
              ? "translate-y-0 opacity-100"
              : "pointer-events-none translate-y-2 opacity-0"
          }`}
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={toggleActiveCollapsed}
              className="ui-interactive flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-2 text-left"
            >
              <ChevronIcon
                className={`text-gray-400 transition-transform duration-200 ease-fluid ${
                  activeCollapsed ? "-rotate-90" : ""
                }`}
              />
              <span className="text-sm font-semibold text-gray-100">
                Active downloads
              </span>
              <span className="rounded-full bg-accent px-2 py-0.5 text-xs font-bold text-on-accent">
                <RollingNumber value={activeCount} />
              </span>
            </button>
            <div className="flex shrink-0 gap-2">
              {!isAdmin ? (
                queuePaused && (
                  <span className="rounded-lg bg-ink-800 px-3 py-1.5 text-xs font-medium text-gray-300">
                    Paused by an administrator
                  </span>
                )
              ) : queuePaused ? (
                <button
                  type="button"
                  onClick={() => resumeQueue()}
                  className={button("primary", "xs")}
                >
                  Resume all
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => pauseQueue()}
                  className={button("secondary", "xs")}
                >
                  Pause all
                </button>
              )}
            </div>
          </div>
          {!queuePaused && !queueHeldReason && (
            <p className="mb-3 px-2 text-xs text-muted">
              Downloads continue in the background.
            </p>
          )}
          {queueHeldReason && (
            <p
              role="status"
              className="mb-3 rounded-lg bg-warning/10 px-3 py-2 text-sm text-warning"
            >
              {queueHeldReason}. Waiting downloads start by themselves when
              there is room.
              {isAdmin && (
                <>
                  {" "}
                  <Link
                    to="/settings?tab=system"
                    className="underline hover:no-underline"
                  >
                    Storage settings
                  </Link>
                </>
              )}
            </p>
          )}
          <Collapse open={!activeCollapsed}>
            <div className="space-y-4">
              {cardJobs.map((job) => (
                <div
                  key={job.id}
                  id={`download-${job.id}`}
                  role="group"
                  aria-label={job.title_override ?? job.title ?? job.url}
                  tabIndex={-1}
                  className="rounded-xl outline-hidden transition-[opacity,translate] duration-200 ease-fluid focus-visible:ring-2 focus-visible:ring-accent starting:translate-y-2 starting:opacity-0 motion-reduce:starting:translate-y-0"
                >
                  <DownloadJobCard
                    job={job}
                    live={progress[job.id]}
                    channels={channels}
                    active
                    canGoNext={isWaiting(job) && job !== waitingJobs[0]}
                  />
                  {foldWaiting && isWaiting(job) && (
                    <button
                      type="button"
                      onClick={() => closeJob(job.id)}
                      className="mt-1 text-xs text-accent hover:underline"
                    >
                      Back to Up next
                    </button>
                  )}
                </div>
              ))}
              {foldWaiting && (
                <UpNext
                  jobs={waitingJobs}
                  progress={progress}
                  opened={openedJobs}
                  onOpen={openJob}
                />
              )}
            </div>
          </Collapse>
        </section>
      )}

      {jobs.length > 0 && activeCount === 0 && recentJobs.length === 0 && (
        <div className="mt-6 space-y-4">
          {jobs.map((job) => (
            <DownloadJobCard
              key={job.id}
              job={job}
              live={progress[job.id]}
              channels={channels}
              active={isActiveJob(job, progress[job.id])}
            />
          ))}
        </div>
      )}

      {recentJobs.length > 0 && (
        <div className="mt-6">
          <div className="mb-3 flex items-center justify-between gap-3">
            <h2 className="text-sm font-medium text-gray-400">
              Recent downloads
            </h2>
            {recentJobs.some(
              (j) =>
                j.status === "completed" ||
                j.status === "error" ||
                j.status === "cancelled"
            ) && (
              <button
                type="button"
                onClick={() => void clearFinished()}
                className="text-xs text-muted hover:text-accent"
              >
                {isAdmin ? "Clear all" : "Clear yours"}
              </button>
            )}
          </div>
          <div className="space-y-4">
            {recentJobs.map((job) => (
              <div
                key={job.id}
                className="transition-[opacity,translate] duration-200 ease-fluid starting:translate-y-2 starting:opacity-0 motion-reduce:starting:translate-y-0"
              >
                <DownloadJobCard
                  job={job}
                  live={progress[job.id]}
                  channels={channels}
                />
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
