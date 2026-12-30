import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import { usePlaybackActions } from "../context/PlaybackContext";
import { useLiveNow, useSubscribe } from "../queries/follows";
import { useDownloads } from "../context/DownloadContext";
import { useGridColumns } from "../hooks/useGridColumns";
import { useKeptForBack } from "../hooks/useKeptForBack";
import { normalizeChannelUrl } from "../utils/followUrl";
import { useAlgorithmPanelHere, useHelpChat } from "../context/HelpChatContext";
import { useToast } from "../context/ToastContext";
import {
  DISCOVER_PAGE_SIZE,
  useRecTopics,
  useRecTuning,
} from "../queries/discover";
import { queryKeys } from "../queries/keys";
import type {
  ChannelFeedEntry,
  DiscoverCategory,
  DiscoverFeed,
  DiscoverItem,
  DiscoverStatus,
  SuggestedChannel,
  SuggestedChannels as SuggestedChannelsPage,
} from "../types";
import { button } from "./buttons";
import CategoryChips from "./CategoryChips";
import ChannelFeedCard from "./ChannelFeedCard";
import RecMenu from "./discover/RecMenu";
import { SOURCE } from "./discover/sources";
import { useHideLive } from "./discover/useHideLive";
import SuggestedChannels from "./discover/SuggestedChannels";
import WhyDialog from "./discover/WhyDialog";
import { CloseIcon, RefreshIcon, SlidersIcon } from "./icons";
import LoadingIndicator, { LoadingMark } from "./LoadingIndicator";
import LiquidGlass from "./LiquidGlass";
import { PULL_REFRESH_EVENT } from "./PullToRefresh";
import VideoCard from "./VideoCard";
import { useSettings } from "../hooks/useSettings";
import { getJson, setJson } from "../storage";
import { normalizeLoadingStyle } from "../loadingStyles";
import { videoGridClassName } from "../pages/library/videoGridClassName";

/**
 * How many cards come before the channel suggestions: four full rows, or as many
 * full rows as there are, so no row above them is cut short.
 */
function suggestionsAfter(columns: number, cards: number): number {
  const full = Math.floor(cards / columns) * columns;
  return Math.min(columns * 4, full || cards);
}
const STATUS_POLL_MS = 8000;
/** The "Looking on YouTube is off" notice, once closed on this device. */
const OFF_NOTICE_KEY = "horde.discover-off-notice-dismissed";
const isTrue = (v: unknown): v is true => v === true;
/** Icon and name on phones' square buttons, the name alone from `md`. */
const ACTION_BTN =
  "max-md:flex max-md:h-10 max-md:w-10 max-md:items-center max-md:justify-center max-md:p-0";
/** Stop asking after this long (the gatherer may be waiting on YouTube). */
const STATUS_POLL_MAX = 40;
/** At the end of a category while more is looked for: ask again this often. */
const MORE_POLL_MS = 3000;
const MORE_POLL_MAX = 40;

type ChannelHit = { name: string; url: string | null };

/** The feed as it was left, for Back. */
interface LeftFeed {
  tuning: string | null;
  seed: number | undefined;
  category: number | null;
  items: DiscoverItem[];
  cursor: string | null;
  status: DiscoverStatus | null;
  suggested: { category: number | null; items: SuggestedChannel[] };
  looseKeys: Set<string>;
  more: DiscoverFeed["more"];
  categories: DiscoverCategory[];
  freshReady: boolean;
  lastRun: string | null;
}

function channelOf(item: DiscoverItem): ChannelHit {
  if (item.video) {
    return {
      name: item.video.channel ?? "",
      url: item.video.channel_url ?? null,
    };
  }
  return {
    name: item.stream?.channel ?? "",
    url: item.stream?.channel_url ?? null,
  };
}

function titleOf(item: DiscoverItem): string {
  return item.video?.title ?? item.stream?.title ?? "";
}

/**
 * The first page loaded ahead or shown last time this session, however long
 * ago: it fills the tab at once while the current one loads.
 */
function lastFirstPage(
  queryClient: ReturnType<typeof useQueryClient>
): DiscoverFeed | undefined {
  return queryClient.getQueryData<DiscoverFeed>(queryKeys.discover.firstPage);
}

function newSeed(): number {
  return Math.floor(Math.random() * 2 ** 31);
}

/**
 * Recommended: the library, listed channels and videos found on YouTube,
 * mixed into one feed (familiar channels, more like what you watch, new
 * channels, and throwbacks), with channels to follow.
 */
export default function DiscoverHome({
  sidebarCollapsed,
  onChannelClick,
}: {
  sidebarCollapsed: boolean;
  onChannelClick: (hit: ChannelHit) => void;
}) {
  const { showToast, showError } = useToast();
  const { addToQueue } = usePlaybackActions();
  const { can, isAdmin } = useAuth();
  const { subscribe } = useSubscribe();
  const { submitDownload } = useDownloads();
  const [settings] = useSettings();
  const showSources = settings.showRecommendedSources;
  const queryClient = useQueryClient();
  const { algorithmOpen, setAlgorithmOpen } = useHelpChat();
  useAlgorithmPanelHere();
  const [whyItem, setWhyItem] = useState<DiscoverItem | null>(null);
  // Back shows every card again, in the order it had: nothing is asked for.
  const [left, keep] = useKeptForBack<LeftFeed>(queryKeys.discover.left);
  const asLeft = useRef(Boolean(left));
  // Re-rank when the algorithm changes (the panel saves it; not on first load).
  const tuning = useRecTuning().data?.values;
  const topicsQuery = useRecTopics();
  // Topics settled (loaded, or failed: then tuning changes still re-rank).
  const topicsSettled = topicsQuery.isSuccess || topicsQuery.isError;
  const tuningKey = JSON.stringify(
    tuning && topicsSettled ? [tuning, topicsQuery.data?.items ?? []] : null
  );
  const lastTuning = useRef<string | null>(left?.tuning ?? null);
  useEffect(() => {
    if (tuningKey === "null") return;
    if (lastTuning.current !== null && lastTuning.current !== tuningKey)
      setReloadKey((k) => k + 1);
    lastTuning.current = tuningKey;
  }, [tuningKey]);
  // Undefined: the server's seed of the day, so a plain reload keeps the order.
  const [seed, setSeed] = useState<number | undefined>(left?.seed);
  const [reloadKey, setReloadKey] = useState(0);
  /** The open category's id (null: the whole feed, "For you"). */
  const [category, setCategory] = useState<number | null>(
    left?.category ?? null
  );
  // Loaded ahead by the home page, or shown last time: shown at once, then
  // asked for again (quietly) so the visit counts and the order is current.
  const [preview] = useState(() =>
    left ? undefined : lastFirstPage(queryClient)
  );
  const quietLoad = useRef(Boolean(preview));
  /** Cards the user took off ("Not interested", a blocked channel). */
  const removedKeys = useRef(new Set<string>());
  const [items, setItems] = useState<DiscoverItem[]>(
    () => left?.items ?? preview?.items ?? []
  );
  const [cursor, setCursor] = useState<string | null>(
    () => left?.cursor ?? preview?.next_cursor ?? null
  );
  const [status, setStatus] = useState<DiscoverStatus | null>(
    () => left?.status ?? preview?.status ?? null
  );
  /** Channel suggestions, and the category they are for (null: "For you"). */
  const [suggested, setSuggested] = useState<LeftFeed["suggested"]>(
    () =>
      left?.suggested ?? {
        category: null,
        items:
          queryClient.getQueryData<SuggestedChannelsPage>(
            queryKeys.discover.channels
          )?.items ?? [],
      }
  );
  const channels = suggested.category === category ? suggested.items : [];
  const setChannels = (
    update: (prev: SuggestedChannel[]) => SuggestedChannel[]
  ) => setSuggested((s) => ({ ...s, items: update(s.items) }));
  /** In a category: the looser matches (they follow "Further afield"). */
  const [looseKeys, setLooseKeys] = useState<Set<string>>(
    () => left?.looseKeys ?? new Set()
  );
  /** In a category, at the end of what Horde knows: is more on its way? */
  const [more, setMore] = useState<DiscoverFeed["more"]>(left?.more ?? "none");
  /**
   * At the end of a category with more on its way and none arrived yet: the
   * next request waits `MORE_POLL_MS` instead of following the scroll.
   */
  const [waitingMore, setWaitingMore] = useState(false);
  const morePolls = useRef(0);
  const [loading, setLoading] = useState(!left && !preview);
  const [categories, setCategories] = useState<DiscoverCategory[]>(
    () => left?.categories ?? preview?.categories ?? []
  );
  /** Re-ranking with cards on screen: keep them, dimmed, instead of a spinner. */
  const [updating, setUpdating] = useState(false);
  const hasItems = useRef(false);
  hasItems.current = items.length > 0;
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [freshReady, setFreshReady] = useState(left?.freshReady ?? false);
  const [offNoticeClosed, setOffNoticeClosed] = useState(() =>
    getJson(OFF_NOTICE_KEY, isTrue, false)
  );
  const [downloading, setDownloading] = useState<Set<string>>(new Set());
  const sentinelRef = useRef<HTMLDivElement>(null);
  const [columns, gridRef] = useGridColumns(4);
  const splitAt = suggestionsAfter(columns, items.length);
  const runAtLoad = useRef<string | null>(left?.lastRun ?? null);
  // Bumped on every reload, so a "load more" answer for an older list is dropped.
  const generation = useRef(0);
  keep.current =
    loading || updating || items.length === 0
      ? undefined
      : {
          tuning: tuningKey === "null" ? null : tuningKey,
          seed,
          category,
          items,
          cursor,
          status,
          suggested,
          looseKeys,
          more,
          categories,
          freshReady,
          lastRun: runAtLoad.current,
        };

  const gridClass = videoGridClassName(sidebarCollapsed);

  useEffect(() => {
    if (asLeft.current) {
      asLeft.current = false;
      return;
    }
    let active = true;
    generation.current += 1;
    if (quietLoad.current) quietLoad.current = false;
    else if (hasItems.current) setUpdating(true);
    else setLoading(true);
    setError(null);
    setFreshReady(false);
    // A request waiting on the old list's end must not land on the new one.
    setWaitingMore(false);
    api
      .getDiscoverFeed({
        limit: DISCOVER_PAGE_SIZE,
        seed,
        category: category ?? undefined,
      })
      .then((page) => {
        if (!active) return;
        // A card taken off while this was loading stays off.
        setItems(page.items.filter((i) => !removedKeys.current.has(i.key)));
        setCategories(page.categories ?? []);
        // The open category is gone (the interests were grouped anew).
        if (
          category !== null &&
          !(page.categories ?? []).some((c) => c.id === category)
        )
          setCategory(null);
        setLooseKeys(
          new Set(
            page.loose_from != null
              ? page.items.slice(page.loose_from).map((i) => i.key)
              : []
          )
        );
        setMore(page.more ?? "none");
        setWaitingMore(false);
        morePolls.current = 0;
        setCursor(page.next_cursor ?? null);
        setStatus(page.status);
        queryClient.setQueryData(queryKeys.discover.mix, page.mix ?? []);
        queryClient.setQueryData(
          queryKeys.discover.blocked,
          page.blocked ?? []
        );
        runAtLoad.current = page.status.last_run_at ?? null;
        // Today's order: shown at once the next time the tab opens.
        if (seed === undefined && category === null)
          queryClient.setQueryData(queryKeys.discover.firstPage, page);
      })
      .catch(() => {
        if (active) setError("Could not load recommendations.");
      })
      .finally(() => {
        if (active) {
          setLoading(false);
          setUpdating(false);
        }
      });
    api
      .getSuggestedChannels(seed, undefined, category ?? undefined)
      .then((data) => {
        if (!active) return;
        setSuggested({ category, items: data.items });
        if (seed === undefined && category === null)
          queryClient.setQueryData(queryKeys.discover.channels, data);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [seed, reloadKey, category, queryClient]);

  // While the gatherer works for us, watch for it to finish: an empty feed
  // reloads by itself, a full one offers the new picks.
  const gathering = Boolean(status?.gathering);
  const empty = items.length === 0;
  useEffect(() => {
    if (!gathering) return;
    let polls = 0;
    const timer = window.setInterval(() => {
      polls += 1;
      if (polls > STATUS_POLL_MAX) {
        window.clearInterval(timer);
        return;
      }
      api
        .getDiscoverStatus()
        .then((next) => {
          setStatus(next);
          const ran = next.last_run_at ?? null;
          if (next.gathering || ran === runAtLoad.current) return;
          runAtLoad.current = ran;
          if (empty) setReloadKey((k) => k + 1);
          else setFreshReady(true);
        })
        .catch(() => undefined);
    }, STATUS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [gathering, empty]);

  const loadMore = useCallback(async () => {
    if (loadingMore || !cursor) return;
    const gen = generation.current;
    setLoadingMore(true);
    try {
      const page = await api.getDiscoverFeed({
        cursor,
        limit: DISCOVER_PAGE_SIZE,
        category: category ?? undefined,
      });
      if (gen !== generation.current) return; // The list was reloaded meanwhile.
      setItems((prev) => {
        const seen = new Set(prev.map((i) => i.key));
        return [...prev, ...page.items.filter((i) => !seen.has(i.key))];
      });
      // Loose from here on this page, or already on an earlier one.
      setLooseKeys((prev) => {
        const from = prev.size > 0 ? 0 : page.loose_from;
        if (from == null) return prev;
        const next = new Set(prev);
        for (const item of page.items.slice(from)) next.add(item.key);
        return next;
      });
      // More is being looked for and none has come yet: ask again shortly,
      // for a while, then call it the end.
      const waiting = page.more === "loading" && page.items.length === 0;
      if (waiting) morePolls.current += 1;
      else morePolls.current = 0;
      if (waiting && morePolls.current > MORE_POLL_MAX) {
        setWaitingMore(false);
        setMore("exhausted");
        setCursor(null);
        return;
      }
      setWaitingMore(waiting);
      setMore(page.more ?? "none");
      setCursor(page.next_cursor ?? null);
    } catch {
      if (gen === generation.current) setCursor(null);
    } finally {
      setLoadingMore(false);
    }
  }, [cursor, loadingMore, category]);

  useEffect(() => {
    // Waiting for more at the end: the timer below asks, not the scroll (a
    // new observer reports at once, which would ask again without a pause).
    if (!cursor || waitingMore) return;
    const el = sentinelRef.current;
    if (!el) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) void loadMore();
      },
      { rootMargin: "320px" }
    );
    io.observe(el);
    return () => io.disconnect();
  }, [cursor, loadMore, waitingMore]);

  useEffect(() => {
    if (!waitingMore || loadingMore) return;
    const timer = window.setTimeout(() => void loadMore(), MORE_POLL_MS);
    return () => window.clearTimeout(timer);
  }, [waitingMore, loadingMore, loadMore]);

  const refresh = () => {
    setSeed(newSeed());
    api
      .refreshDiscover()
      .then((r) => {
        if (r.queued) {
          showToast(r.detail);
          setStatus((s) => (s ? { ...s, gathering: true } : s));
        }
      })
      .catch(() => undefined);
  };

  // Pulling the installed app down reshuffles, like Refresh, instead of
  // reloading the page into the same order.
  useEffect(() => {
    const onPull = (e: Event) => {
      e.preventDefault();
      refresh();
    };
    window.addEventListener(PULL_REFRESH_EVENT, onPull);
    return () => window.removeEventListener(PULL_REFRESH_EVENT, onPull);
  });

  /** The page loaded ahead no longer matches: the next open asks afresh. */
  const dropPreview = () => {
    queryClient.removeQueries({ queryKey: queryKeys.discover.firstPage });
    queryClient.removeQueries({ queryKey: queryKeys.discover.channels });
  };

  const notInterested = (item: DiscoverItem) => {
    dropPreview();
    removedKeys.current.add(item.key);
    const index = items.findIndex((i) => i.key === item.key);
    const putBack = () => {
      removedKeys.current.delete(item.key);
      setItems((prev) => {
        if (prev.some((i) => i.key === item.key)) return prev;
        const next = [...prev];
        next.splice(Math.max(0, index), 0, item);
        return next;
      });
    };
    setItems((prev) => prev.filter((i) => i.key !== item.key));
    api
      .addRecFeedback("video", item.key, titleOf(item))
      .then((row) =>
        showToast("You won't see this video here again", {
          action: {
            label: "Undo",
            onClick: () => {
              void api.removeRecFeedback(row.id).catch(() => undefined);
              putBack();
            },
          },
        })
      )
      .catch(() => {
        showError("Could not save that");
        putBack();
      });
  };

  const blockChannel = (item: DiscoverItem) => {
    const { name, url } = channelOf(item);
    const removed = items.filter((i) => channelOf(i).name === name);
    const forget = () =>
      removed.forEach((i) => removedKeys.current.delete(i.key));
    dropPreview();
    removed.forEach((i) => removedKeys.current.add(i.key));
    setItems((prev) => prev.filter((i) => channelOf(i).name !== name));
    api
      .addRecFeedback("channel", url ?? "", name)
      .then((row) =>
        showToast(`You won't see ${name} here again`, {
          action: {
            label: "Undo",
            onClick: () => {
              void api.removeRecFeedback(row.id).catch(() => undefined);
              forget();
              setReloadKey((k) => k + 1);
            },
          },
        })
      )
      .catch(() => {
        showError("Could not save that");
        forget();
        setItems((prev) => [...prev, ...removed]);
      });
  };

  // The live list is re-read every minute: its counts keep the live cards'
  // viewers current while the feed stays as it was loaded. Asking for it also
  // keeps the server checking who is live: on a phone nothing else does.
  const { live: liveNow } = useLiveNow({ enabled: category === null });
  // Horde checks only while somebody looks, so a broadcast may turn up just
  // after the feed was loaded without it: load it again, once, unless the user
  // is further down the list already.
  const missesLive =
    liveNow.length > 0 && !items.some((i) => i.reason.kind === "live");
  const reloadedForLive = useRef(Boolean(left));
  useEffect(() => {
    if (!missesLive || loading || reloadedForLive.current) return;
    reloadedForLive.current = true;
    if (window.scrollY > 200) return;
    quietLoad.current = true;
    setReloadKey((k) => k + 1);
  }, [missesLive, loading]);
  const liveViewers = useMemo(
    () => new Map(liveNow.map((b) => [b.video_id, b.viewers ?? null])),
    [liveNow]
  );

  const hideLive = useHideLive((url) =>
    setItems((prev) =>
      prev.filter(
        (i) =>
          !(
            i.reason.kind === "live" &&
            i.stream?.channel_url &&
            (normalizeChannelUrl(i.stream.channel_url) ??
              i.stream.channel_url) === url
          )
      )
    )
  );

  const subscribeChannel = async (ch: SuggestedChannel) => {
    dropPreview();
    try {
      await subscribe(ch.url, ch.name);
      if (can("download") && !ch.indexed) {
        // Listing the channel's uploads lets them join Recommended.
        await api
          .indexChannelCatalog({ url: ch.url, channel: ch.name })
          .catch(() => undefined);
      }
      setChannels((prev) => prev.filter((c) => c.url !== ch.url));
      showToast(`Subscribed to ${ch.name}`);
    } catch {
      showError(`Could not subscribe to ${ch.name}`);
    }
  };

  const dismissChannel = (ch: SuggestedChannel) => {
    dropPreview();
    setChannels((prev) => prev.filter((c) => c.url !== ch.url));
    api
      .addRecFeedback("suggestion", ch.url, ch.name)
      .catch(() => showError("Could not save that"));
  };

  const downloadStream = (entry: ChannelFeedEntry) => {
    if (!entry.url || downloading.has(entry.url)) return;
    setDownloading((prev) => new Set(prev).add(entry.url));
    void submitDownload(entry.url, settings.defaultDownloadPreset, {
      title: entry.title ?? undefined,
      channel: entry.channel ?? "Unknown channel",
    })
      .then(() => showToast("Download queued"))
      .catch((err: unknown) =>
        showError(
          err instanceof Error ? err.message : "Could not start download"
        )
      )
      .finally(() =>
        setDownloading((prev) => {
          const next = new Set(prev);
          next.delete(entry.url);
          return next;
        })
      );
  };

  // Live states say what is happening now; "off" is a standing fact, so it
  // can be closed once read.
  const statusLine = !status
    ? null
    : !status.enabled
      ? null
      : status.backing_off
        ? "YouTube asked Horde to slow down; looking for new videos again later."
        : status.gathering
          ? "Looking on YouTube for videos you might like…"
          : null;
  const showOffNotice = status?.enabled === false && !offNoticeClosed;
  // Turned on since: the note comes back if it is ever turned off again.
  const discoveryOn = status?.enabled === true;
  useEffect(() => {
    if (!discoveryOn || !offNoticeClosed) return;
    setJson(OFF_NOTICE_KEY, false);
    setOffNoticeClosed(false);
  }, [discoveryOn, offNoticeClosed]);
  const closeOffNotice = () => {
    setJson(OFF_NOTICE_KEY, true);
    setOffNoticeClosed(true);
  };

  /** A new set of picks is on its way (first load or reshuffle). */
  const reloading = loading || updating;
  const actions = (
    <>
      <button
        type="button"
        aria-pressed={algorithmOpen}
        onClick={() => setAlgorithmOpen(!algorithmOpen)}
        className={`${button("secondary", "sm")} ${ACTION_BTN} ${algorithmOpen ? "border-accent text-accent" : ""}`}
        title="See and change how this feed is picked"
        data-horde="open-algorithm"
      >
        <SlidersIcon className="text-base md:hidden" />
        <span className="max-md:sr-only">Algorithm</span>
      </button>
      <button
        type="button"
        onClick={refresh}
        className={`${button("secondary", "sm")} ${ACTION_BTN} md:inline-flex md:items-center md:gap-1.5`}
        title={
          status?.enabled === false
            ? "Reshuffle the less certain picks"
            : "Reshuffle, and look for new videos on YouTube"
        }
        aria-busy={reloading || undefined}
      >
        {/* Turns while new picks load, beside the name on wider screens too. */}
        <RefreshIcon
          className={`text-base ${reloading ? "motion-safe:animate-spin" : "md:hidden"}`}
        />
        <span className="max-md:sr-only">Refresh</span>
      </button>
    </>
  );

  /** The first card past the close matches still on screen: the divider's. */
  const firstLooseKey = items.find((i) => looseKeys.has(i.key))?.key ?? null;
  const card = (item: DiscoverItem) => {
    const channel = channelOf(item);
    const video = item.video;
    return (
      <Fragment key={item.key}>
        {item.key === firstLooseKey && (
          <h2
            data-horde="rec-further-afield"
            className="col-span-full flex items-center gap-3 pt-2 text-sm font-medium text-muted max-sm:px-3"
          >
            Further afield
            <span aria-hidden="true" className="h-px flex-1 bg-ink-700" />
          </h2>
        )}
        <div
          className="group ui-card-hover-area group/rec relative"
          data-rec-key={item.key}
          // Why it is here, on hover; the outline already says where it is from.
          title={item.reason.detail ?? item.reason.text}
        >
          <span className="sr-only">{SOURCE[item.source].label}.</span>
          {item.video ? (
            <VideoCard video={item.video} layout="feed" />
          ) : item.stream ? (
            <ChannelFeedCard
              entry={item.stream}
              viewers={
                item.stream.id ? liveViewers.get(item.stream.id) : undefined
              }
              channelName={item.stream.channel || "Unknown channel"}
              layout="grid"
              inLibrary={false}
              onDownload={() => item.stream && downloadStream(item.stream)}
              downloading={downloading.has(item.stream.url)}
              skipRemotePreview
              onChannelClick={onChannelClick}
            />
          ) : null}
          {showSources && SOURCE[item.source].outline && (
            <span
              aria-hidden="true"
              data-horde="source-outline"
              className={`pointer-events-none absolute inset-0 sm:rounded-xl ${SOURCE[item.source].outline}`}
            />
          )}
          <RecMenu
            channel={channel.name || null}
            onWhy={() => setWhyItem(item)}
            onQueue={
              video
                ? () => {
                    addToQueue(video);
                    showToast("Added to the queue");
                  }
                : undefined
            }
            onNotInterested={() => notInterested(item)}
            onBlockChannel={() => blockChannel(item)}
            onHideLive={
              item.reason.kind === "live" && item.stream?.channel_url
                ? () =>
                    item.stream?.channel_url &&
                    hideLive(item.stream.channel_url, channel.name || null)
                : undefined
            }
            className="absolute left-2 top-2 z-10 opacity-0 transition-opacity duration-150 focus-within:opacity-100 group-hover/rec:opacity-100 [@media(hover:none)]:opacity-100"
          />
        </div>
      </Fragment>
    );
  };

  return (
    <div className="space-y-3 sm:space-y-4">
      {statusLine && (
        <p className="text-sm text-muted" aria-live="polite">
          {statusLine}
        </p>
      )}
      {showOffNotice && (
        <div
          data-horde="discover-off-notice"
          className="flex items-start gap-2 text-sm text-muted"
        >
          <p className="min-w-0 flex-1">
            Looking on YouTube is off, so these come from your library and
            listed channels.{" "}
            {isAdmin ? (
              <Link
                to="/settings?tab=library&find=discovery"
                className="text-accent hover:underline"
              >
                Turn it on
              </Link>
            ) : (
              "An admin can turn it on in Settings."
            )}
          </p>
          <button
            type="button"
            onClick={closeOffNotice}
            className="ui-interactive -m-2 flex h-10 w-10 shrink-0 items-center justify-center rounded-lg hover:text-gray-200"
            aria-label="Hide this note"
            title="Hide this note"
          >
            <CloseIcon />
          </button>
        </div>
      )}
      <CategoryChips
        categories={categories}
        active={category}
        onSelect={setCategory}
        actions={actions}
      />
      {freshReady && (
        <div className="flex justify-center">
          <button
            type="button"
            onClick={() => setReloadKey((k) => k + 1)}
            className={`${button("primary", "sm")} !rounded-full`}
          >
            Show new picks
          </button>
        </div>
      )}

      {loading ? (
        <LoadingIndicator />
      ) : error ? (
        <div className="py-16 text-center text-muted">
          <p className="text-sm">{error}</p>
        </div>
      ) : items.length === 0 ? (
        <div className="py-16 text-center text-muted">
          <p className="text-lg">
            {gathering
              ? "Finding videos for you…"
              : "Nothing to recommend yet."}
          </p>
          <p className="mt-1 text-sm">
            {gathering
              ? "This takes a minute or two the first time."
              : "Watch a few videos, subscribe to some channels, or list a channel's videos."}
          </p>
        </div>
      ) : (
        <>
          {updating && (
            // Fixed below the top bar, so it stays in sight however far
            // the dimmed cards are scrolled. (Sticky would not: the app's
            // column clips sideways, which makes it the sticky container.)
            <div className="pointer-events-none fixed inset-x-0 top-[calc(env(safe-area-inset-top)+5rem)] z-20 flex justify-center px-3">
              <div
                role="status"
                className="ui-panel ui-glass-host relative flex w-fit flex-col items-center gap-1 rounded-xl border border-ink-700 bg-ink-900/95 px-4 pb-2.5 pt-2 text-sm text-gray-200 shadow-lg"
              >
                <LiquidGlass legible />
                {/* The animation on its own line, the words under it. */}
                <LoadingMark
                  style={normalizeLoadingStyle(settings.loadingStyle)}
                  compact
                />
                <span>Loading new picks…</span>
              </div>
            </div>
          )}
          <div
            ref={gridRef}
            className={`${gridClass} transition-opacity duration-200 ${updating ? "opacity-60" : ""}`}
            aria-busy={updating || undefined}
          >
            {items.slice(0, splitAt).map(card)}
            <SuggestedChannels
              channels={channels}
              onSubscribe={
                can("manage_subscriptions") ? subscribeChannel : undefined
              }
              onDismiss={dismissChannel}
              onOpen={(ch) => onChannelClick({ name: ch.name, url: ch.url })}
            />
            {items.slice(splitAt).map(card)}
          </div>
          <div ref={sentinelRef} className="h-4" />
          {(loadingMore || (more === "loading" && cursor)) && (
            <LoadingIndicator />
          )}
          {category !== null && more === "exhausted" && !cursor && (
            <p
              data-horde="rec-category-end"
              className="py-6 text-center text-sm text-muted"
            >
              That's everything for now.
            </p>
          )}
        </>
      )}
      {whyItem && (
        <WhyDialog
          item={whyItem}
          onClose={() => setWhyItem(null)}
          onOpenAlgorithm={() => {
            setWhyItem(null);
            setAlgorithmOpen(true);
          }}
        />
      )}
    </div>
  );
}
