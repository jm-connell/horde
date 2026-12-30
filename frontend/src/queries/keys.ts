import type { ChannelTab } from "../api";

/**
 * Query keys, one place. A key starts with the area so `invalidateQueries({
 * queryKey: queryKeys.videos.all })` hits every list and detail of that area.
 */
export const queryKeys = {
  app: {
    settings: ["app", "settings"] as const,
    presets: ["app", "presets"] as const,
  },
  preview: {
    meta: (url: string) => ["preview", "meta", url] as const,
    download: (url: string) => ["preview", "download", url] as const,
    ai: (url: string) => ["preview", "ai", url] as const,
    related: (url: string) => ["preview", "related", url] as const,
  },
  discover: {
    tuning: ["discover", "tuning"] as const,
    /** The latest feed's asked-for and actual mix (written by the feed page). */
    mix: ["discover", "mix"] as const,
    topics: ["discover", "topics"] as const,
    algorithms: ["discover", "algorithms"] as const,
    /** What each blocked topic left out of the latest feed (the feed page writes it). */
    blocked: ["discover", "blocked"] as const,
    /** The feed's first page (today's order), loaded ahead or last shown. */
    firstPage: ["discover", "first-page"] as const,
    /** Channel suggestions for today's order. */
    channels: ["discover", "channels"] as const,
    /** The feed as it was left, for Back (useKeptForBack). */
    left: ["discover", "left"] as const,
  },
  ai: {
    status: ["ai", "status"] as const,
    costs: ["ai", "costs"] as const,
    models: (target: "chat" | "embed", baseUrl: string) =>
      ["ai", "models", target, baseUrl] as const,
    helpCatalog: ["ai", "help-catalog"] as const,
    helpInfo: ["ai", "help-info"] as const,
  },
  modelTests: {
    all: ["model-tests"] as const,
    overview: ["model-tests", "overview"] as const,
    testSet: ["model-tests", "test-set"] as const,
    reports: ["model-tests", "report"] as const,
    report: (id: number) => ["model-tests", "report", id] as const,
    /** Keyed on the request body, so each choice is asked for once. */
    estimate: (body: string) => ["model-tests", "estimate", body] as const,
  },
  system: {
    stats: ["system", "stats"] as const,
    activity: ["system", "activity"] as const,
    update: ["system", "update"] as const,
    storage: ["system", "storage"] as const,
    securityChecklist: ["system", "security-checklist"] as const,
    monitoringToken: ["system", "monitoring-token"] as const,
    /** `filters`: the level, text, request and job a reader asked for. */
    serverLog: (filters: string) => ["system", "server-log", filters] as const,
    serverLogTail: (filters: string, after: number) =>
      ["system", "server-log-tail", filters, after] as const,
  },
  compat: {
    summary: ["compat", "summary"] as const,
  },
  channels: {
    all: ["channels"] as const,
    list: (sort: string | undefined, order: string | undefined) =>
      ["channels", "list", sort ?? "", order ?? ""] as const,
    catalogStatus: ["channels", "catalog-status"] as const,
    avatar: (url: string) => ["channels", "avatar", url] as const,
    youtubeSearch: (q: string) => ["channels", "youtube-search", q] as const,
    preview: (q: string) => ["channels", "preview", q] as const,
    autodownload: (url: string) => ["channels", "autodownload", url] as const,
    /** What a channel page had loaded, and its own controls, for Back. */
    feeds: ["channels", "feed"] as const,
    feed: (channel: string, part: ChannelTab | "library" | "controls") =>
      ["channels", "feed", channel, part] as const,
    retention: (channel: string) => ["channels", "retention", channel] as const,
    retentionPreview: (channel: string, limits: unknown) =>
      ["channels", "retention-preview", channel, limits] as const,
  },
  metadata: {
    syncStatus: ["metadata", "sync-status"] as const,
  },
  review: {
    count: ["review", "count"] as const,
    sameFiles: ["review", "same-file"] as const,
    sameFile: (id: number) => ["review", "same-file", id] as const,
  },
  downloads: {
    jobs: ["downloads", "jobs"] as const,
    progress: ["downloads", "progress"] as const,
    queue: ["downloads", "queue"] as const,
  },
  videos: {
    all: ["videos"] as const,
    lists: ["videos", "list"] as const,
    list: (filters: unknown) => ["videos", "list", filters] as const,
    /** The lists of the page left last (keepVideoLists). */
    left: ["videos", "left"] as const,
    detail: (id: number) => ["videos", "detail", id] as const,
    related: (id: number) => ["videos", "related", id] as const,
  },
  /** What a home-page search had found, and how it was shown, for Back. */
  search: {
    left: ["search", "left"] as const,
    found: (q: string, source: "stream" | "youtube") =>
      ["search", "left", q, source] as const,
  },
  tags: {
    all: ["tags"] as const,
    stats: (channel: string | undefined) =>
      ["tags", "stats", channel ?? ""] as const,
  },
  follows: {
    list: ["follows", "list"] as const,
    // Under "follows" so following or unfollowing refreshes it too.
    subscriptions: ["follows", "subscriptions"] as const,
  },
  live: {
    now: ["live", "now"] as const,
    channel: (url: string) => ["live", "channel", url] as const,
    viewers: (videoId: string) => ["live", "viewers", videoId] as const,
  },
  playlists: {
    all: ["playlists"] as const,
    list: ["playlists", "list"] as const,
    detail: (id: number) => ["playlists", "detail", id] as const,
    serverCopies: (id: number) => ["playlists", "server-copies", id] as const,
  },
  history: {
    all: ["history"] as const,
    stats: (range: string, youtube: boolean) =>
      ["history", "stats", range, youtube] as const,
    watches: ["history", "watches"] as const,
    continueYoutube: ["history", "continue-youtube"] as const,
    continueStreams: ["history", "continue-streams"] as const,
  },
  takeout: {
    all: ["takeout"] as const,
    history: ["takeout", "history"] as const,
    rewatched: ["takeout", "rewatched"] as const,
  },
  notifications: ["notifications"] as const,
  trash: {
    all: ["trash"] as const,
    summary: ["trash", "summary"] as const,
    list: ["trash", "list"] as const,
  },
  comments: {
    storage: ["comments", "storage"] as const,
    video: (videoId: number) => ["comments", "video", videoId] as const,
    live: (youtubeId: string, limit: number) =>
      ["comments", "live", youtubeId, limit] as const,
  },
  chatReplay: {
    at: (youtubeId: string, bucket: number) =>
      ["chatReplay", "at", youtubeId, bucket] as const,
    next: (youtubeId: string, cursor: string) =>
      ["chatReplay", "next", youtubeId, cursor] as const,
  },
  users: {
    list: ["users", "list"] as const,
  },
  ask: {
    all: ["ask"] as const,
    channels: ["ask", "channels"] as const,
    threads: ["ask", "threads"] as const,
    search: (q: string, channelIds: number[]) =>
      ["ask", "search", q, channelIds] as const,
  },
  backup: {
    all: ["backup"] as const,
    estimate: ["backup", "estimate"] as const,
    settings: ["backup", "settings"] as const,
    status: ["backup", "status"] as const,
    lastRestore: ["backup", "last-restore"] as const,
    /** Every page of the report, for any reason. */
    reportAll: ["backup", "report"] as const,
    report: (reason: string | null) =>
      ["backup", "report", reason ?? "all"] as const,
  },
};
