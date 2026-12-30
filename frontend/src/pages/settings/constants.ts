import type {
  ChannelSort,
  ChatPosition,
  FontSize,
  HoverMotion,
  NavIndicator,
  StreamQuality,
  SubtitleSize,
  Theme,
} from "../../hooks/useSettings";
import type {
  AiChaptersMode,
  AiSchedule,
  AiSettings,
  AiSummaryLength,
  AiWorkloadProfile,
} from "../../types";
import type { AiProcessAction, SettingsTab } from "./types";
import { button } from "../../components/buttons";

export const CHIP =
  "ui-panel ui-interactive rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm font-medium text-gray-300 transition-colors hover:border-accent hover:text-gray-100";
export const CHIP_ACTIVE =
  "ui-panel ui-interactive rounded-lg border border-accent/50 bg-accent/15 px-3 py-2 text-sm font-medium text-accent transition-colors";
export const PANEL_BTN = button("secondary", "sm");
export const INPUT =
  "ui-panel w-full max-w-md rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent";
/** Short values: numbers, filters, times. */
export const INPUT_COMPACT =
  "ui-panel w-28 rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent";
/** Shorter host / URL fields beside action buttons. */
export const INPUT_INLINE =
  "ui-panel w-56 max-w-full rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent";
/** Narrower API key field. */
export const INPUT_KEY =
  "ui-panel w-48 max-w-full rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent";

export const CATALOG_INDEX_TIP =
  "YouTube channels only. When you download from a channel or open its feed, Horde lists that channel’s uploads in the background (titles, then descriptions for the newest 200) so feed search works across the library without loading every page from YouTube. Non-YouTube sources are skipped. Settings → System → Refresh video lists catches new channels and new uploads on ready lists; Full relist re-walks every channel. What Ask indexes (what channels say in their videos) is separate: Settings → Library → Ask.";
export const STORAGE_LIMIT_TIP =
  "Downloads wait, and start again by themselves, while the library is at this size. A download that has already started is allowed to finish, so the library can pass the limit by about one video per download slot. Imports are not held. Downloads also wait when the disk is nearly full (less than HORDE_MIN_FREE_GB free, 2 GB by default).";
export const CATALOG_MAX_TIP =
  "How many of each YouTube channel’s uploads Horde lists, newest first, for channel feed search and auto-download. It does not limit how many videos you can download or how many Ask indexes. Values above 1000 can take a long time and may slow other YouTube work while listing.";
export const DIRECT_YOUTUBE_SEARCH_TIP =
  "When on, a channel page’s search box also asks YouTube for that channel’s uploads that are not already in the results. Search text is sent to YouTube. YouTube-linked channels only; the YT control in a channel’s search box can override this per channel.";
export const DIRECT_YOUTUBE_SEARCH_CHANNEL_TIP =
  "Search this channel on YouTube. Search text is sent to YouTube.";
export const YOUTUBE_VIDEO_SEARCH_TIP =
  "When on, the main search bar also shows videos from all of YouTube that are not already in your library or channel video lists. Search text is sent to YouTube. Results load after you pause typing, or immediately if you press Enter. The YT control in the search bar toggles the same setting.";
export const YOUTUBE_VIDEO_SEARCH_HEADER_TIP = "Toggle YouTube search results";
export const DISCOVERY_TIP =
  "Every few hours, for people who opened Recommended lately, Horde makes a few YouTube searches built from their interests and reads the up next list of videos they liked (at most 7 calls a person, 20 seconds apart and 30 an hour in all, behind anything you are doing). The search words are sent to YouTube. If YouTube pushes back, Horde waits before asking again.";
export const METADATA_INTERVAL_TIP =
  "How often Horde refreshes library video metadata and relists stale channel video lists in full.";

export const STATUS_TIPS = {
  horde:
    "The Horde release this install runs (a build from source without one shows its commit). Compared to GitHub so you can see if an update is available. Install it from the Updates section above.",
  ytdlp:
    "The downloader Horde uses to fetch metadata and video files from YouTube and other sites. Keep it current — extractors break when sites change.",
  pot: "YouTube issues Proof-of-Origin (PO) tokens to tell real players from bots. Horde’s bgutil-pot sidecar mints them for yt-dlp. If this is down or not set up, downloads and previews often fail with bot-check errors. Docker Compose starts it for you; YTDLP_POT_BASE_URL is where Horde looks for it.",
  ai: "The AI provider (any OpenAI-compatible endpoint: OpenRouter, Ollama, LM Studio, …) used for summaries, tags, chat, and embeddings. Configure it under AI → Providers.",
  cookies:
    "Browser or Netscape cookies for yt-dlp. Horde leaves them off public requests and only attaches them after an age-restricted or members-only block on that one video. Bot checks use the PO token sidecar, not cookies. This still identifies your account to YouTube for those gated videos.",
  library:
    "How many videos Horde has in its database and how much space they use — downloads and imports, including any still waiting in the import queue.",
  pendingImport:
    "Files in the Import queue that still need a title and channel before they join the library (dropped or scanned media).",
  downloads:
    "Download jobs that are queued or in progress. “Paused” means the download queue is stopped.",
  aiQueue:
    "Background AI work (embeddings, tags, summaries). Depth is waiting jobs; running/failed show worker progress. A blocked reason means the provider isn’t usable.",
  catalogQueue:
    "Channel video lists — walking YouTube upload lists so feed search works beyond the visible page.",
  extractFailure:
    "The most recent yt-dlp metadata error (bot check, age-restricted/private, PO token, and similar), including the video or channel it happened on. A video's own state (not out yet, removed, members-only) is not shown here.",
  disk: "Free space on the downloads volume versus total size. Downloads and imports will fail if this runs out.",
} as const;

/** The steps of the interface, text and card size settings. */
export const FONT_SIZE_OPTIONS: { value: FontSize; label: string }[] = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
  { value: "xl", label: "XL" },
];

export const CHAT_POSITION_OPTIONS: {
  value: ChatPosition;
  label: string;
}[] = [
  { value: "beside", label: "Beside the video" },
  { value: "below", label: "Under the video" },
];

export const STREAM_QUALITY_OPTIONS: {
  value: StreamQuality;
  label: string;
}[] = [
  { value: "auto", label: "Auto" },
  { value: "2160", label: "4K" },
  { value: "1440", label: "1440p" },
  { value: "1080", label: "1080p" },
  { value: "720", label: "720p" },
  { value: "480", label: "480p" },
];

export const AI_PROCESS_CATCH_UP: {
  action: AiProcessAction;
  label: string;
  description: string;
}[] = [
  {
    action: "all_recent",
    label: "Process recent",
    description:
      "Queue missing embeddings and AI tags for videos watched or added in the last 30 days, then refresh categories.",
  },
  {
    action: "all_full",
    label: "Process full library",
    description:
      "Queue missing embeddings and AI tags across the whole library, then refresh categories.",
  },
];

export const AI_PROCESS_JOBS: {
  action: AiProcessAction;
  label: string;
  description: string;
}[] = [
  {
    action: "embeds",
    label: "Embed missing videos",
    description:
      "Compute embeddings for videos that have none, are stale, or were embedded with a different embedding model.",
  },
  {
    action: "reindex_embeds",
    label: "Re-embed everything",
    description:
      "Queue every video for embedding again (even if already queued) and refresh categories when done. Use this after changing the embedding model.",
  },
  {
    action: "missing_tags",
    label: "Enrich missing tags",
    description:
      "Ask the background model to suggest tags only for videos that do not have AI tags yet.",
  },
  {
    action: "full_tags",
    label: "Re-tag entire library",
    description:
      "Re-run AI tag enrichment for every unlocked video. Heavier than enriching missing tags only.",
  },
  {
    action: "categories",
    label: "Refresh categories",
    description:
      "Invent browse categories from a diverse sample, then rematch shelves using embeddings. Run after re-embedding if you changed the embedding model.",
  },
];

export const EMBED_MODEL_TIP =
  "Embedding model — turns each video into embeddings used for semantic search, related videos, and filling category shelves. On Ollama, nomic-embed-text is a solid default (~0.5–1GB VRAM); on OpenRouter or OpenAI, openai/text-embedding-3-small. Leave empty to turn embeddings off. Changing it requires re-embedding the library.";
export const BACKGROUND_MODEL_TIP =
  "Background model — the jobs that run for every video: summaries, chapters, tags, category chips and duplicate checks. A cheap, fast model is right here. Ask answers with the Assistant model above. On Ollama, 3B-class models need about 3–6GB of VRAM.";

export const HELP_MODEL_TIP =
  "Assistant model — the model Ask answers with: questions about channels, about a video and about Horde. Ask reads dozens of passages and cites each one, so a stronger model answers noticeably better; pick any model here without paying more for summaries and tags, which stay on the background model. It also invents the library's AI categories, one request per refresh. Left empty it is the background model, except on OpenRouter with a preset background model, where it is z-ai/glm-5.3-flash.";

export const SUBTITLE_SIZES: { value: SubtitleSize; label: string }[] = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
];

export const SPEED_STEPS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3];

export const CHANNEL_SORT_OPTIONS: { value: ChannelSort; label: string }[] = [
  { value: "recent_download", label: "Recent download" },
  { value: "video_count", label: "Video count" },
  { value: "alphabetical", label: "Alphabetical" },
  { value: "subscriber_count", label: "Subscriber count" },
];

/** Dark palettes first, then light, then Custom; `group` heads each run. */
export const THEMES: {
  value: Theme;
  label: string;
  preview: string;
  group: "Dark" | "Light" | "Custom";
}[] = [
  {
    value: "default",
    label: "Default (cyan)",
    preview: "#22d3ee",
    group: "Dark",
  },
  {
    value: "oled",
    label: "OLED (true black)",
    preview: "#22d3ee",
    group: "Dark",
  },
  {
    value: "terminal",
    label: "Terminal (green)",
    preview: "#4ade80",
    group: "Dark",
  },
  { value: "nord", label: "Nord", preview: "#88c0d0", group: "Dark" },
  {
    value: "indigo",
    label: "Midnight Indigo",
    preview: "#6366f1",
    group: "Dark",
  },
  { value: "cyber", label: "Neon Cyber", preview: "#00f5ff", group: "Dark" },
  { value: "sunset", label: "Warm Sunset", preview: "#ff6b35", group: "Dark" },
  { value: "forest", label: "Forest Deep", preview: "#22c55e", group: "Dark" },
  { value: "slate", label: "Slate Minimal", preview: "#60a5fa", group: "Dark" },
  {
    value: "light",
    label: "Minimal Neutrals + Teal",
    preview: "#14b8a6",
    group: "Light",
  },
  {
    value: "earthy",
    label: "Earthy Modern",
    preview: "#854d0e",
    group: "Light",
  },
  {
    value: "frozen",
    label: "Frozen Blue Minimal",
    preview: "#0ea5e9",
    group: "Light",
  },
  {
    value: "mocha",
    label: "Soft Mocha & Sage",
    preview: "#a78bfa",
    group: "Light",
  },
  { value: "custom", label: "Custom", preview: "#22d3ee", group: "Custom" },
];

export const TABS: { id: SettingsTab; label: string }[] = [
  { id: "appearance", label: "Appearance" },
  { id: "library", label: "Library" },
  { id: "playback", label: "Playback" },
  { id: "ai", label: "AI" },
  { id: "system", label: "System" },
];

/** Tabs that configure the whole server; members never see them. */
export const ADMIN_ONLY_TABS: ReadonlySet<SettingsTab> = new Set([
  "ai",
  "system",
]);

export const AI_SCHEDULE_OPTIONS: {
  value: AiSchedule;
  label: string;
  description: string;
}[] = [
  {
    value: "on_download",
    label: "On download",
    description:
      "Embed and enrich tags when a video finishes downloading, and queue missing embeddings when the GPU job queue is idle",
  },
  {
    value: "timer",
    label: "Timer",
    description: "Periodically embed videos that have no embeddings",
  },
  {
    value: "set_time",
    label: "Set time",
    description: "Run once per day at a chosen local clock time",
  },
  {
    value: "on_request",
    label: "When requested",
    description: "No automatic work — use Run now below",
  },
];

export const WORKLOAD_TIP =
  "Applies with any provider. Light keeps invent samples and embedding queues " +
  "small for quieter runs. Normal is the balanced default. Heavy uses larger invent " +
  "samples, deeper subtitle context, and bigger embedding batches — more processing time, " +
  "better coverage on large libraries. When the provider is Ollama, applying a workload " +
  "also picks and downloads models that fit its GPU.";

export const VRAM_OVERRIDE_TIP =
  "When Ollama runs on another PC, Horde cannot always read that GPU. Enter its VRAM in " +
  "GB (e.g. 12 for an RTX 4070 or RX 7800 XT) so workload and model picks match Ollama. " +
  "Leave blank to autodetect: same-host probes NVIDIA, AMD (ROCm/sysfs), or Intel DRM; " +
  "remote tries Ollama’s /api/info when available.";

export const SUMMARY_LENGTH_TIP =
  "How long on-demand Watch summaries should be. Short ≈75–120 words, " +
  "medium ≈200–280, long ≈300–400 (around 350). Medium and long also pull more caption context.";

export const WORKLOAD_OPTIONS: { value: AiWorkloadProfile; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "normal", label: "Normal" },
  { value: "heavy", label: "Heavy" },
];

export const SUMMARY_LENGTH_OPTIONS: {
  value: AiSummaryLength;
  label: string;
}[] = [
  { value: "short", label: "Short" },
  { value: "medium", label: "Medium" },
  { value: "long", label: "Long" },
];

export const CHAPTER_MODE_OPTIONS: { value: AiChaptersMode; label: string }[] =
  [
    { value: "on_download", label: "On download" },
    { value: "on_watch", label: "Watch page" },
  ];

export const DEFAULT_AI: AiSettings = {
  enabled: true,
  base_url: "",
  api_key: "",
  api_key_set: false,
  chat_model: "",
  help_model: "",
  embed_base_url: "",
  embed_api_key: "",
  embed_api_key_set: false,
  embed_model: "",
  show_costs: false,
  weekly_budget_usd: null,
  budget_hard_limit: false,
  schedule: "on_download",
  timer_hours: 6,
  schedule_time: "03:00",
  auto_pull_models: true,
  use_subtitles: true,
  enrich_tags: true,
  tag_rescan_days: 90,
  ai_summaries: true,
  ai_chapters: true,
  ai_chapters_mode: "on_download",
  ai_chat: true,
  summary_length: "short",
  ai_duplicates: true,
  category_min_score: 0.55,
  workload_profile: "normal",
  vram_gb: null,
  paused: false,
};

export const OPENROUTER_PRESETS = [
  {
    id: "budget",
    label: "Budget",
    model: "deepseek/deepseek-v4.1-flash",
    recommended: true,
  },
  {
    id: "best",
    label: "Best",
    model: "openai/gpt-5.6-luna",
    recommended: false,
  },
] as const;

/** The server's `OPENROUTER_ASSISTANT_MODEL` (services/ai/provider.py). */
export const OPENROUTER_ASSISTANT_MODEL = "z-ai/glm-5.3-flash";

/** The Budget preset before it became DeepSeek (the server's
 * `OPENROUTER_FORMER_BUDGET_MODEL`); installs set up then still have it saved. */
export const OPENROUTER_FORMER_BUDGET_MODEL = "google/gemini-2.5-flash-lite";

/**
 * What an empty Assistant model means on OpenRouter while the background model is
 * one of the presets or the former Budget one (the server's
 * `help_model.default_model`). "" when the assistant follows the background model.
 */
export function assistantDefaultModel(
  isOpenRouter: boolean,
  chatModel: string
): string {
  const preset =
    chatModel === OPENROUTER_FORMER_BUDGET_MODEL ||
    OPENROUTER_PRESETS.some((p) => p.model === chatModel);
  return isOpenRouter && preset ? OPENROUTER_ASSISTANT_MODEL : "";
}

/** Pinned at the top of the OpenRouter chat-model dropdown. */
export const OPENROUTER_RECOMMENDED_MODELS = [
  "deepseek/deepseek-v4.1-flash",
  "openai/gpt-5.6-luna",
  "z-ai/glm-5.3-flash",
  "google/gemini-2.5-flash",
  "google/gemini-2.5-flash-lite",
  "google/gemini-3.1-flash-lite",
  "openai/gpt-4.1-nano",
  "openai/gpt-4o-mini",
  "qwen/qwen3.7-flash",
  "deepseek/deepseek-v4-flash",
  "openai/gpt-4.1-mini",
] as const;

export const HOVER_MOTION_OPTIONS: {
  value: HoverMotion;
  label: string;
  description: string;
}[] = [
  { value: "off", label: "Off", description: "No hover motion" },
  {
    value: "subtle",
    label: "Subtle",
    description: "Light lift and brightness on hover",
  },
  {
    value: "lift",
    label: "Lift",
    description: "Cards rise with a soft shadow",
  },
  {
    value: "glow",
    label: "Glow",
    description: "Accent glow around hovered surfaces",
  },
  {
    value: "spotlight",
    label: "Spotlight",
    description: "A soft accent light follows the mouse round a card’s edge",
  },
];

export const NAV_INDICATOR_OPTIONS: {
  value: NavIndicator;
  label: string;
  description: string;
}[] = [
  { value: "none", label: "None", description: "Static active state only" },
  {
    value: "liquid",
    label: "Liquid",
    description: "Jelly pill that morphs between items",
  },
  {
    value: "underline",
    label: "Underline",
    description: "Sliding accent bar under the active item",
  },
  {
    value: "fade",
    label: "Fade",
    description: "Soft pill that eases between items",
  },
  {
    value: "dot",
    label: "Dot",
    description:
      "A dot that stretches as it travels and settles under the item",
  },
  {
    value: "focus",
    label: "Focus",
    description: "Viewfinder corners that glide over and lock onto the item",
  },
];

export const TAB_STORAGE_KEY = "horde.settings.tab";

/** Search words that find the media-server files setting. */
export const MEDIA_SERVER_TERMS = [
  "media server",
  "jellyfin",
  "kodi",
  "plex",
  "nfo",
  "sidecar",
  "artwork",
];
