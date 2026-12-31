import { BACKGROUND_EFFECT_OPTIONS } from "../../effects";
import { EFFECT_CONTROLS } from "../../effects/controls";
import { HOTKEYS } from "../../hotkeys";
import { LOADING_STYLE_SEARCH_KEYWORDS } from "../../loadingStyles";
import type { Permission } from "../../types";
import { TABS } from "./constants";
import type { AiPane, SettingsTab } from "./types";

/** Who sees a setting beyond its tab: administrators, or holders of a permission. */
export type SettingAccess = "admin" | Permission;

/** Whether the signed-in user sees settings marked with `access`. */
export type AccessCheck = (access: SettingAccess) => boolean;

const EVERYONE: AccessCheck = () => true;

export interface SearchRegistryEntry {
  tab: SettingsTab;
  keywords: string;
  /** Which AI pane this entry belongs to, when tab is "ai". */
  pane?: AiPane;
  /** Unset: whoever can open the tab sees it. */
  access?: SettingAccess;
}

/**
 * The animations' names and their own sliders' labels, as search words.
 * Not "None" or "Custom image": everyday words other tabs answer to.
 */
export const BACKGROUND_EFFECT_WORDS = [
  ...BACKGROUND_EFFECT_OPTIONS.slice(2).map((o) => o.label),
  ...Object.values(EFFECT_CONTROLS).flatMap((c) => [
    ...(c.sizeLabel ? [c.sizeLabel] : []),
    ...c.sliders.map((slider) => slider.label),
  ]),
]
  .join(" ")
  .toLowerCase();

/** Search keywords / synonyms → tab. Used for cross-tab search + auto-switch. */
export const SEARCH_REGISTRY: SearchRegistryEntry[] = [
  // Appearance
  {
    tab: "appearance",
    keywords: "theme color palette chrome custom dark light",
  },
  {
    tab: "appearance",
    keywords:
      "font typeface typography google fonts jetbrains roboto ubuntu space grotesk ibm plex inconsolata oxanium source sans electrolize custom font upload font size small medium large xl text size interface size ui size card size zoom scale",
  },
  {
    tab: "appearance",
    keywords: "top bar nav bar navigation menu links header desktop",
  },
  {
    tab: "appearance",
    keywords: `interface motion navigation indicator nav liquid jelly underline fade dot focus glow lift spotlight hover motion cards controls translucent panels panel transparency blur frosted menus dialogs toasts liquid glass tint legibility ${LOADING_STYLE_SEARCH_KEYWORDS}`,
  },
  {
    tab: "appearance",
    keywords: "saved themes save theme save current preset snapshot appearance",
  },
  {
    tab: "appearance",
    keywords:
      "tab bar tabs bottom bar island installed app home screen phone pwa chat order",
  },
  {
    tab: "appearance",
    keywords:
      "custom css enable custom css css stylesheet selector variables data-horde data-page jellyfin theme css",
  },
  {
    tab: "appearance",
    keywords: `background animation atmospheric effects intensity speed size color pause while watching custom image upload blur tint palette rgb wave cool warm mono ${BACKGROUND_EFFECT_WORDS}`,
  },
  // Library
  {
    tab: "library",
    access: "admin",
    keywords:
      "library metadata resync thumbnails captions view counts recommendations household discovery channel catalog video list video lists max videos keep a list of each channel’s uploads refresh automatically every refresh interval what to resync show youtube comments youtube only youtube direct youtube search youtube video search youtube results channel search library search listed save top comments replies",
  },
  {
    tab: "library",
    keywords:
      "homepage continue watching watched progress bar published dates video cards library videos color-code color outline recommended legend source",
  },
  {
    tab: "library",
    keywords:
      "youtube history google takeout import subscriptions playlists watch history history stats",
  },
  {
    tab: "library",
    access: "admin",
    keywords:
      "forget video progress after expiry inactivity days reset watch position",
  },
  {
    tab: "library",
    keywords: "default video sort sort library",
  },
  {
    tab: "library",
    keywords: "ask about horde ask: use my data assistant chat privacy consent",
  },
  {
    tab: "library",
    access: "admin",
    keywords: "media server jellyfin kodi plex nfo sidecar artwork",
  },
  {
    tab: "library",
    keywords: "channel list order sidebar ascending descending",
  },
  {
    tab: "library",
    access: "manage_ask",
    keywords:
      "ask channels ask can answer from channel indexing captions transcripts knowledge index live streams limit newest videos",
  },
  {
    tab: "library",
    access: "admin",
    keywords: "read captions in the background videos indexed per channel",
  },
  {
    tab: "library",
    keywords: "subscriptions subscribe followed channels",
  },
  {
    tab: "library",
    access: "admin",
    keywords:
      "subscribe to new channels from downloads include other users members",
  },
  {
    tab: "library",
    access: "delete_videos",
    keywords:
      "trash bin recycle deleted videos restore undo empty trash delete forever",
  },
  // Playback
  {
    tab: "playback",
    keywords:
      "watch page description related videos autoplay sidebar next part series live chat replay stream chat position beside under the video below ambient light theater glow ambilight",
  },
  {
    tab: "playback",
    keywords:
      "thumbnail previews hover preview preview on hover preview when centered autoplay previews thumbnail card preview mute audio sound desktop mobile phone",
  },
  {
    tab: "playback",
    keywords: "undownloaded channel feed show undownloaded library downloads",
  },
  {
    tab: "playback",
    keywords: "stream quality resolution 4k 1080p 720p streaming auto",
  },
  {
    tab: "playback",
    keywords: "subtitles caption size",
  },
  {
    tab: "playback",
    keywords:
      "sponsorblock sponsor skip ad ads advertising commercial youtube only youtube autoskip auto skip ask to skip prompt selfpromo self promo intro outro interaction filler tangent preview recap music offtopic non-music",
  },
  {
    tab: "playback",
    keywords:
      "playback speed speed default hold hold-click hold speed click to hold speed while holding down",
  },
  {
    tab: "playback",
    keywords: "offline mode offline go offline connection airplane reconnect",
  },
  {
    tab: "playback",
    keywords: `hotkeys shortcuts keyboard keys single arrow keys speech input accessibility ${HOTKEYS.map((h) => h.label.toLowerCase()).join(" ")}`,
  },
  // Downloads (legacy tab, redirected to library)
  {
    tab: "library",
    access: "download",
    keywords:
      "download count navigation badge normalize volume loudness downloads default quality resolution",
  },
  {
    tab: "library",
    access: "admin",
    keywords:
      "compatibility av1 h264 h265 hevc codec transcode format sidecar gpu nvenc playback compatibility convert",
  },
  // AI
  {
    tab: "ai",
    pane: "providers",
    keywords:
      "provider localhost deepseek anthropic together ollama openai lm studio llama.cpp vllm groq gemini mistral connection enable ai base url test gpu vram workload light normal heavy general openrouter api key privacy",
  },
  {
    tab: "ai",
    pane: "providers",
    keywords:
      "cost costs usage billing spend budget limit threshold warn warning weekly dollar openrouter",
  },
  {
    tab: "ai",
    pane: "providers",
    keywords:
      "models embedding chat model background model assistant embeddings vram auto-pull download gpu",
  },
  {
    tab: "ai",
    pane: "jobs",
    keywords:
      "when to run set time on request schedule process run all recent full embeds embeddings rebuild re-embed tags categories timer automatic catch up run now queue pause resume individual steps whole library gpu jobs embedded idle embed missing index missing reindex rebuild indexes",
  },
  {
    tab: "ai",
    pane: "tests",
    keywords:
      "compare models model tests test models evaluation evals benchmark test set judge test writer which model best model recommended cost estimate report basic advanced",
  },
  {
    tab: "ai",
    pane: "features",
    keywords:
      "use subtitles for search and categories in embeddings add tags with ai check for duplicates with ai re-check tags after rescan tag days ai video chat ask conversation subtitles enrich tags duplicate confirmation llm category match strictness score summary summarize captions chapters timestamps transcript short medium long length 3 minutes lyrics on download watch page generate automatic button",
  },
  // System
  {
    tab: "system",
    keywords: "documentation docs wiki manual help guide api swagger",
  },
  {
    tab: "system",
    keywords: "storage disk space library max disk usage limit quota full",
  },
  {
    tab: "system",
    keywords:
      "background tasks background activity channel catalog video list queue ai process metadata sync ffmpeg sprites seek previews thumbnails cpu usage scanner loudness normalization yt-dlp activity refresh catalogs refresh video lists full relist gpu jobs embedded idle embed missing",
  },
  {
    tab: "system",
    keywords:
      "health yt-dlp ollama disk import review downloads gpu system status horde version po token bot check cookies openrouter catalog queue video list queue ai queue",
  },
  {
    tab: "system",
    keywords:
      "updates update upgrade version release cron truenas github git pull docker rebuild",
  },
  {
    tab: "system",
    keywords:
      "backup restore export import move migrate passphrase automatic backups folder network share",
  },
  {
    tab: "system",
    keywords:
      "security two-step two factor 2fa totp authenticator https internet exposure checklist",
  },
  {
    tab: "system",
    keywords:
      "monitoring token api token bearer prometheus metrics homepage grafana dashboard stats",
  },
  {
    tab: "system",
    keywords:
      "notifications notify alerts push ntfy discord webhook home assistant n8n node-red message failed download disk full update live channel send test",
  },
  {
    tab: "system",
    keywords:
      "reset factory wipe erase setup wizard restore defaults media library",
  },
  {
    tab: "system",
    keywords:
      "resources cpu ram memory gpu vram temperature nvidia amd intel rocm none detected passthrough",
  },
  {
    tab: "system",
    keywords:
      "server log logs log debug errors warnings requests troubleshooting docker logs",
  },
];

export interface AccountSection {
  label: string;
  /** Its `data-setting` on the Account page (`?find=`). */
  find: string;
  keywords: string;
  access?: SettingAccess;
}

/** What is on the Account page, which a search here leads to. */
const ACCOUNT_SECTIONS: AccountSection[] = [
  { label: "Profile", find: "profile", keywords: "picture avatar username" },
  { label: "Change password", find: "password", keywords: "sign in login" },
  {
    label: "Two-factor authentication",
    find: "two-factor",
    keywords:
      "two-step two factor 2fa totp authenticator app recovery codes login",
  },
  {
    label: "Downloads on shared devices",
    find: "shared-downloads",
    keywords: "offline saved videos private share other accounts",
  },
  {
    label: "Recommendation algorithm",
    find: "recommended-algorithm",
    keywords: "recommended feed tune shorts",
  },
  {
    label: "Hidden from recommendations",
    find: "recommendations",
    keywords: "not interested recommended channels videos",
  },
  {
    label: "Signed-in devices",
    find: "devices",
    keywords: "sessions browsers sign out log out",
  },
  {
    label: "Users",
    find: "users",
    keywords: "accounts members people household permissions add user",
    access: "admin",
  },
  {
    // In a member's editor, which is closed until somebody opens it.
    label: "Parental controls: edit a member under Users",
    find: "users",
    keywords:
      "kids children child limit allowed channels restrict hide comments live chat youtube links",
    access: "admin",
  },
  {
    label: "Invite links",
    find: "invites",
    keywords: "invitation new member account join sign up register",
    access: "admin",
  },
];

/** The Account page's sections the user has that match. */
export function matchingAccountSections(
  query: string,
  allowed: AccessCheck
): AccountSection[] {
  if (!query) return [];
  return ACCOUNT_SECTIONS.filter(
    (s) =>
      (!s.access || allowed(s.access)) &&
      matchesQuery(query, s.label, s.keywords)
  );
}

export function matchesQuery(
  query: string,
  ...parts: (string | undefined | null)[]
): boolean {
  if (!query) return true;
  const hay = parts.filter(Boolean).join(" ").toLowerCase();
  if (hay.includes(query)) return true;
  // Also match when every query token starts a word of the haystack, in any
  // order ("top bar" is not "desktop" and "sidebar"). The lists leave out the
  // "Show" many settings' names start with.
  const words = hay.split(/[^\p{L}\p{N}]+/u);
  const tokens = query
    .split(/[^\p{L}\p{N}]+/u)
    .filter((t) => t && t !== "show");
  return (
    tokens.length > 0 &&
    tokens.every((t) => words.some((word) => word.startsWith(t)))
  );
}

export function tabMatchesQuery(
  tabId: SettingsTab,
  query: string,
  allowed: AccessCheck = EVERYONE
): boolean {
  if (!query) return true;
  return SEARCH_REGISTRY.some(
    (entry) =>
      entry.tab === tabId &&
      (!entry.access || allowed(entry.access)) &&
      matchesQuery(query, entry.keywords)
  );
}

/** The first of `tabs` (default: all) with a setting the user sees that matches. */
export function firstMatchingTab(
  query: string,
  allowed: AccessCheck = EVERYONE,
  tabs: readonly { id: SettingsTab }[] = TABS
): SettingsTab | null {
  if (!query) return null;
  for (const t of tabs) {
    if (tabMatchesQuery(t.id, query, allowed)) return t.id;
  }
  return null;
}

export function firstMatchingAiPane(query: string): AiPane | null {
  if (!query) return null;
  for (const pane of ["providers", "features", "jobs", "tests"] as AiPane[]) {
    if (
      SEARCH_REGISTRY.some(
        (entry) =>
          entry.tab === "ai" &&
          entry.pane === pane &&
          matchesQuery(query, entry.keywords)
      )
    ) {
      return pane;
    }
  }
  return null;
}

export function resolveAiPaneParam(raw: string | null): AiPane | null {
  if (
    raw === "providers" ||
    raw === "features" ||
    raw === "jobs" ||
    raw === "tests"
  )
    return raw;
  return null;
}
