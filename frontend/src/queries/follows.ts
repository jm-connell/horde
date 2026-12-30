import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ApiError } from "../api/client";
import { describeError } from "../apiErrors";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { appSettingsQuery } from "./app";
import {
  followOf,
  isYoutubeChannelUrl,
  normalizeChannelUrl,
} from "../utils/followUrl";
import type {
  ChannelAvatar,
  ChannelFeedEntry,
  FollowedChannel,
  LiveChannel,
  Subscription,
} from "../types";
import { queryKeys } from "./keys";

const NO_FOLLOWS: FollowedChannel[] = [];
const NO_LIVE: LiveChannel[] = [];
const NO_SUBSCRIPTIONS: Subscription[] = [];

/** Channels the signed-in user follows. */
export function useFollows(enabled = true) {
  const query = useQuery({
    queryKey: queryKeys.follows.list,
    queryFn: ({ signal }) => api.listFollows({ signal }),
    enabled,
  });
  return { ...query, follows: query.data?.items ?? NO_FOLLOWS };
}

/**
 * Whether to offer a subscription beside a download from this channel: it is a
 * YouTube channel, not subscribed to and never turned down, and the
 * administrator chose to ask (`follows.new_channel_mode`).
 */
export function useSubscribeOffer(
  channelUrl: string | null | undefined,
  channelName: string | null | undefined
): boolean {
  const { can, isAdmin } = useAuth();
  const settings = useQuery(appSettingsQuery()).data;
  const asked =
    isYoutubeChannelUrl(channelUrl) &&
    can("manage_subscriptions") &&
    settings?.new_channel_subscribe === "ask" &&
    (isAdmin || settings.new_channel_subscribe_members);
  const { data, follows } = useFollows(asked);
  if (!asked || !channelUrl || !data) return false;
  const url = normalizeChannelUrl(channelUrl);
  return (
    url !== null &&
    !followOf(follows, url, channelName ?? null) &&
    !(data.declined ?? []).includes(url)
  );
}

/** The Subscriptions page: follows, automatic downloads and cleanup rules. */
export function useSubscriptions() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: queryKeys.follows.subscriptions,
    queryFn: async ({ signal }) => {
      const list = await api.listSubscriptions({ signal });
      // The pictures the server knows come along: no request for each of them.
      for (const s of list.items)
        if (s.avatar_url)
          queryClient.setQueryData<ChannelAvatar>(
            queryKeys.channels.avatar(s.channel_url),
            { url: s.avatar_url, subscriber_count: s.subscriber_count }
          );
      return list;
    },
  });
  return { ...query, items: query.data?.items ?? NO_SUBSCRIPTIONS };
}

function useInvalidateFollows() {
  const queryClient = useQueryClient();
  return () => {
    // Live cards ride on the Recommended page loaded ahead.
    queryClient.removeQueries({ queryKey: queryKeys.discover.firstPage });
    return Promise.all([
      // "follows" also covers the Subscriptions page.
      queryClient.invalidateQueries({ queryKey: ["follows"] }),
      queryClient.invalidateQueries({ queryKey: queryKeys.live.now }),
      // Its captions are read no further once nobody subscribes.
      queryClient.invalidateQueries({ queryKey: queryKeys.ask.channels }),
    ]);
  };
}

export function useFollowMutation() {
  const invalidate = useInvalidateFollows();
  return useMutation({
    mutationFn: ({ url, name }: { url: string; name?: string | null }) =>
      api.followChannel(url, name),
    onSuccess: invalidate,
  });
}

export function useUnfollowMutation() {
  const invalidate = useInvalidateFollows();
  return useMutation({
    mutationFn: (url: string) => api.unfollowChannel(url),
    onSuccess: invalidate,
  });
}

/** Hide (or show again) a followed channel's live streams. */
export function useHideLiveMutation() {
  const invalidate = useInvalidateFollows();
  return useMutation({
    mutationFn: ({ url, hide }: { url: string; hide: boolean }) =>
      api.setFollowHideLive(url, hide),
    onSuccess: invalidate,
  });
}

/**
 * Follow state of one channel page and a toggle for it. `followable` is false
 * when the channel has no YouTube URL (nothing to follow).
 */
export function useChannelFollow(
  channelUrl: string | null,
  channelName: string | null
) {
  const followable = isYoutubeChannelUrl(channelUrl);
  const { follows } = useFollows(followable);
  const { showError } = useToast();
  const { subscribe, pending: subscribing } = useSubscribe();
  const unfollow = useUnfollowMutation();
  const hideLive = useHideLiveMutation();
  const normalized = channelUrl ? normalizeChannelUrl(channelUrl) : null;
  const row = normalized
    ? followOf(follows, normalized, channelName)
    : undefined;
  const rowUrl = row?.channel_url ?? normalized;
  const followed = !!row;
  const toggle = () => {
    if (!channelUrl) return;
    if (followed && rowUrl) unfollow.mutate(rowUrl);
    else
      subscribe(channelUrl, channelName).catch((err: unknown) =>
        showError(`Could not subscribe: ${describeError(err)}`)
      );
  };
  return {
    followable,
    followed,
    /** Its live streams are hidden (it stays followed). */
    liveHidden: !!row?.hide_live,
    setLiveHidden: (hide: boolean) =>
      rowUrl && hideLive.mutate({ url: rowUrl, hide }),
    pending: subscribing || unfollow.isPending || hideLive.isPending,
    toggle,
  };
}

/**
 * Followed channels that are live. Polls every minute while the tab is
 * visible, and more often while the server is catching up: it checks channels
 * only while somebody asks here. With `enabled: false` nothing is fetched at all.
 */
export function useLiveNow({ enabled }: { enabled: boolean }) {
  const query = useQuery({
    queryKey: queryKeys.live.now,
    queryFn: ({ signal }) => api.getLiveNow({ signal }),
    enabled,
    staleTime: 30_000,
    refetchInterval: (q) =>
      q.state.data?.checking && q.state.status === "success" ? 5_000 : 60_000,
    refetchIntervalInBackground: false,
  });
  return { ...query, live: query.data?.items ?? NO_LIVE };
}

/**
 * How many are watching a live broadcast now (null once it is not live, or
 * while unknown). The server reads YouTube at most every 15 seconds per
 * broadcast; this asks as often while the tab is visible.
 */
export function useLiveViewers(videoId: string | null) {
  const query = useQuery({
    queryKey: queryKeys.live.viewers(videoId ?? ""),
    queryFn: ({ signal }) => api.getLiveViewers(videoId ?? "", { signal }),
    enabled: Boolean(videoId),
    staleTime: 10_000,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
  });
  return query.data?.viewers ?? null;
}

/** What a YouTube channel's page shows of it: picture and subscribers. */
export function useChannelFace(url: string | null) {
  return useQuery({
    queryKey: queryKeys.channels.avatar(url ?? ""),
    queryFn: ({ signal }) => api.getChannelAvatar(url ?? "", { signal }),
    enabled: Boolean(url),
    staleTime: Infinity,
  });
}

/** A YouTube channel's profile picture URL (null when it has none or is not known). */
export function useChannelAvatar(url: string | null) {
  return useChannelFace(url).data?.url ?? null;
}

function liveFeedEntry(live: LiveChannel): ChannelFeedEntry {
  return {
    id: live.video_id,
    url: live.watch_url,
    title: live.title ?? null,
    thumbnail_url: live.thumbnail_url,
    view_count: null,
    in_library: false,
    live_status: "is_live",
    youtube_watched: false,
  };
}

/**
 * The broadcasts a channel is live with right now, as feed entries (empty when
 * it is not live; several when it runs more than one at once), and how many
 * watch each, by YouTube id. Re-checked every two minutes while the page is
 * open.
 */
export function useChannelLive(url: string | null) {
  const query = useQuery({
    queryKey: queryKeys.live.channel(url ?? ""),
    queryFn: ({ signal }) => api.getChannelLive(url ?? "", { signal }),
    enabled: Boolean(url),
    staleTime: 60_000,
    refetchInterval: 120_000,
    refetchIntervalInBackground: false,
  });
  const broadcasts = query.data?.broadcasts;
  const live = query.data?.live;
  const { entries, viewers } = useMemo(() => {
    // An older server answers with `live` only.
    const list = broadcasts ?? (live ? [live] : NO_LIVE);
    const watching: Record<string, number> = {};
    for (const b of list) {
      if (b.viewers != null) watching[b.video_id] = b.viewers;
    }
    return { entries: list.map(liveFeedEntry), viewers: watching };
  }, [broadcasts, live]);
  return { ...query, entries, viewers };
}

/**
 * Whether subscribing may turn Ask on for the channel, as the server decides
 * (`follows.may_index_on_subscribe`): with Manage channel indexing, or while
 * the administrator includes this account's new channels.
 */
export function useMayIndexOnSubscribe(): boolean {
  const { can, isAdmin } = useAuth();
  const settings = useQuery(appSettingsQuery()).data;
  if (can("manage_ask")) return true;
  if (!settings || !can("manage_subscriptions")) return false;
  return (
    settings.new_channel_subscribe !== "never" &&
    (isAdmin || settings.new_channel_subscribe_members)
  );
}

/**
 * Subscribe to a channel and, where allowed, turn Ask on for it (its newest
 * videos, up to the limit).
 */
export function useSubscribe() {
  const { showToast, showError } = useToast();
  const queryClient = useQueryClient();
  const follow = useFollowMutation();
  const mayIndex = useMayIndexOnSubscribe();

  const indexFor = async (channelUrl: string, name: string) => {
    try {
      const done = await api.indexSubscribedChannel(channelUrl);
      // YouTube's name for it, when the subscription had none yet.
      const shown = done.channel_name ?? name;
      void queryClient.invalidateQueries({ queryKey: queryKeys.ask.channels });
      void queryClient.invalidateQueries({ queryKey: ["follows"] });
      if (done.indexed && !done.already) {
        showToast(`Indexing ${shown} for Ask and search`);
      }
    } catch (err) {
      // No full-text search here, or a link Ask cannot read as a channel:
      // the subscription stands and there is nothing to turn on.
      if (
        err instanceof ApiError &&
        (err.code === "unavailable" || err.code === "invalid_channel")
      )
        return;
      showError(`Could not turn Ask on for ${name}: ${describeError(err)}`);
    }
  };

  const subscribe = async (
    url: string,
    name?: string | null,
    { indexAsk = true }: { indexAsk?: boolean } = {}
  ): Promise<FollowedChannel> => {
    const followed = await follow.mutateAsync({ url, name });
    const shown = followed.channel_name ?? name ?? followed.channel_url;
    if (indexAsk && mayIndex) void indexFor(followed.channel_url, shown);
    return followed;
  };

  /**
   * Have a channel's new uploads downloaded, for everyone and whether or not
   * this account subscribes to it. Where that is on already it stays as it is.
   */
  const turnOnDownloads = async (
    url: string,
    channel: string,
    preset: string
  ) => {
    const current = await api.getChannelAutodownload({ url });
    if (!current.enabled) {
      await api.updateChannelAutodownload({
        url,
        channel,
        enabled: true,
        previous_mode: "none",
        quality_preset: preset,
        include_completed_streams: false,
      });
    }
    // Subscribing read the list before automatic downloads were on.
    void queryClient.invalidateQueries({
      queryKey: queryKeys.follows.subscriptions,
    });
    void queryClient.invalidateQueries({
      queryKey: ["channels", "autodownload"],
    });
  };

  /** Subscribe and, with a preset, have the channel's new uploads downloaded. */
  const subscribeAndDownload = async (
    url: string,
    name: string,
    { indexAsk, preset }: { indexAsk: boolean; preset: string | null }
  ) => {
    const followed = await subscribe(url, name, { indexAsk });
    const channel = followed.channel_name ?? name;
    if (preset) await turnOnDownloads(followed.channel_url, channel, preset);
    showToast(
      preset
        ? `Subscribed to ${channel}; new uploads will download by themselves`
        : `Subscribed to ${channel}`
    );
  };

  /** Have a channel's new uploads downloaded without subscribing to it. */
  const downloadNewUploads = async (
    url: string,
    name: string,
    preset: string
  ) => {
    await turnOnDownloads(url, name, preset);
    showToast(`New uploads of ${name} will download by themselves`);
  };

  return {
    subscribe,
    subscribeAndDownload,
    downloadNewUploads,
    pending: follow.isPending,
    mayIndex,
  };
}
