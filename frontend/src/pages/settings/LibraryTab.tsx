import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { useHelpChat } from "../../context/HelpChatContext";
import { useSettingsPage } from "./context";
import { useLibraryState } from "./useLibraryState";
import { Chip, Fold, Section, SettingRow, Toggle } from "./ui";
import {
  CATALOG_INDEX_TIP,
  CATALOG_MAX_TIP,
  CHANNEL_SORT_OPTIONS,
  DIRECT_YOUTUBE_SEARCH_TIP,
  YOUTUBE_VIDEO_SEARCH_TIP,
  DISCOVERY_TIP,
  INPUT_COMPACT,
  MEDIA_SERVER_TERMS,
  METADATA_INTERVAL_TIP,
  PANEL_BTN,
  SUBHEAD,
} from "./constants";
import {
  LIBRARY_SORT_OPTIONS,
  type LibrarySort,
} from "../../hooks/useLibrarySort";
import HelpTip from "../../components/HelpTip";
import ThemedSelect from "../../components/ThemedSelect";
import { DEFAULT_PRESET_OPTIONS } from "../../presets";
import AskLimitSetting from "./AskLimitSetting";
import AskReadingSetting from "./AskReadingSetting";
import AskChannelsSection from "./AskChannelsSection";
import CommentsSetting from "./CommentsSetting";
import HelpDataSection from "./HelpDataSection";
import MediaServerFiles from "./MediaServerFiles";
import PlaybackCompatPicker from "./PlaybackCompatPicker";
import TrashSection from "./TrashSection";
import SubscriptionsSection from "./SubscriptionsSection";
import YoutubeHistorySection from "./YoutubeHistorySection";

const EXPIRY_TERMS = [
  "forget video progress",
  "progress expiry",
  "inactivity",
  "days",
  "reset watch position",
];

const YOUTUBE_HISTORY_TERMS = [
  "youtube history",
  "google takeout",
  "playlists",
  "takeout",
  "import",
  "subscriptions",
  "watch history",
  "history stats",
];

const ASK_CHANNEL_TERMS = [
  "ask",
  "channels ask can answer from",
  "newest videos",
  "channel indexing",
  "ask channels",
  "captions",
  "transcripts",
  "knowledge",
  "index",
  "indexed",
  "limit",
  "max videos",
  "live streams",
];

/** The administrator's part of Ask, found by the settings' names too. */
const ASK_READING_TERMS = [
  ...ASK_CHANNEL_TERMS,
  "read captions in the background",
];
const ASK_LIMIT_TERMS = [...ASK_CHANNEL_TERMS, "videos indexed per channel"];

const SUBSCRIPTION_TERMS = [
  "subscriptions",
  "subscribe",
  "new channels",
  "followed channels",
  "members",
];

const HELP_DATA_TERMS = [
  "ask",
  "ask: use my data",
  "ask about horde",
  "assistant",
  "chat",
  "privacy",
  "consent",
];

/** Folded away: a search or a link for one of them opens it. */
const VIDEO_LIST_TERMS = [
  "advanced",
  "channel catalog",
  "video lists",
  "listed",
  "uploads",
  "max videos",
];

const DOWNLOAD_PREF_TERMS = [
  "download count",
  "navigation",
  "badge",
  "normalize volume",
  "loudness",
  "downloads",
  "default quality",
  "resolution",
];

const COMPAT_TERMS = [
  "compatibility",
  "av1",
  "h264",
  "h265",
  "hevc",
  "codec",
  "format",
  "transcode",
  "sidecar",
  "gpu",
  "nvenc",
  "playback compatibility",
  "convert",
];

export default function LibraryTab() {
  const { q, match, settings, update, showError, showToast } =
    useSettingsPage();
  const { isAdmin, can } = useAuth();
  const helpChat = useHelpChat();
  // Download preferences only matter to someone who may download (admins can).
  const canDownload = can("download");
  const linked = new URLSearchParams(useLocation().search).get("find");
  const [listsOpen, setListsOpen] = useState(false);
  if (linked === "video-lists" && !listsOpen) setListsOpen(true);
  const listsShown = listsOpen || (q !== "" && match(...VIDEO_LIST_TERMS));
  const {
    appSettings,
    catalogMaxInput,
    setCatalogMaxInput,
    syncIntervalInput,
    setSyncIntervalInput,
    saveCatalogSettings,
    saveMediaSidecars,
    removeMediaSidecars,
    metadataSyncFields,
    toggleSyncField,
    resyncAllMetadata,
    metadataSyncing,
    metadataSyncStatus,
    expiryInput,
    setExpiryInput,
    saveExpiry,
    systemStats,
  } = useLibraryState();

  return (
    <>
      <Section
        first
        title="Display"
        hidden={
          !match(
            "homepage",
            "library videos",
            "color",
            "outline",
            "recommended",
            "legend",
            "source",
            "continue watching",
            "live streams",
            "followed channels",
            "follow",
            "progress bar",
            "watched",
            "published dates",
            "video cards",
            ...(isAdmin ? EXPIRY_TERMS : []),
            "default video sort",
            "sort",
            "library",
            "channel list order",
            "sidebar",
            "ascending",
            "descending"
          )
        }
      >
        <div className="space-y-4">
          <SettingRow
            anchor="show-continue-watching"
            title="Show continue watching"
            hidden={!!q && !match("continue watching", "homepage")}
            control={
              <Toggle
                checked={settings.showContinueWatching}
                onChange={() =>
                  update({
                    showContinueWatching: !settings.showContinueWatching,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="show-live-streams"
            title="Show live streams"
            description="In the sidebar."
            hidden={!!q && !match("live streams", "live", "subscri")}
            control={
              <Toggle
                checked={settings.showLiveStreams}
                onChange={() =>
                  update({ showLiveStreams: !settings.showLiveStreams })
                }
              />
            }
          />
          <SettingRow
            anchor="recommended-sources"
            title="Color-code Recommended"
            description="Downloaded, from your channels, or new to you."
            hidden={
              !!q &&
              !match("color", "outline", "recommended", "legend", "source")
            }
            control={
              <Toggle
                checked={settings.showRecommendedSources}
                onChange={() =>
                  update({
                    showRecommendedSources: !settings.showRecommendedSources,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="progress-continue-watching"
            title="Progress bar on continue watching"
            hidden={
              !!q && !match("progress bar", "watched", "continue watching")
            }
            control={
              <Toggle
                checked={settings.showProgressOnContinueWatching}
                onChange={() =>
                  update({
                    showProgressOnContinueWatching:
                      !settings.showProgressOnContinueWatching,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="progress-all-videos"
            title="Progress bar on all library videos"
            hidden={!!q && !match("progress bar", "watched", "library videos")}
            control={
              <Toggle
                checked={settings.showProgressOnAllVideos}
                onChange={() =>
                  update({
                    showProgressOnAllVideos: !settings.showProgressOnAllVideos,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="card-dates"
            title="Show dates on video cards"
            hidden={!!q && !match("published dates", "video cards")}
            control={
              <Toggle
                checked={settings.showCardDates}
                onChange={() =>
                  update({ showCardDates: !settings.showCardDates })
                }
              />
            }
          />
        </div>

        {/* Server-wide: it resets everyone's saved positions. */}
        {isAdmin && (
          <div
            data-setting="progress-expiry"
            className="mt-6 border-t border-ink-700 pt-6"
          >
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
              Forget video progress after
            </h3>
            <div className="flex items-center gap-3">
              <input
                type="number"
                min={1}
                max={365}
                aria-label="Forget video progress after, in days"
                value={expiryInput}
                onChange={(e) => setExpiryInput(e.target.value)}
                className={INPUT_COMPACT}
              />
              <span className="text-sm text-gray-400">days</span>
              <button
                onClick={saveExpiry}
                disabled={
                  !appSettings ||
                  parseInt(expiryInput, 10) === appSettings.progress_expiry_days
                }
                className={PANEL_BTN}
              >
                Save
              </button>
            </div>
          </div>
        )}

        <div
          data-setting="default-sort"
          className="mt-6 border-t border-ink-700 pt-6"
        >
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted">
            Default video sort
          </h3>
          <div className="flex flex-wrap gap-2">
            {LIBRARY_SORT_OPTIONS.filter((o) => o.value !== "random").map(
              (opt) => (
                <Chip
                  key={opt.value}
                  active={settings.defaultLibrarySort === opt.value}
                  onClick={() =>
                    update({ defaultLibrarySort: opt.value as LibrarySort })
                  }
                >
                  {opt.label}
                </Chip>
              )
            )}
          </div>
        </div>

        <div
          data-setting="channel-sort"
          className="mt-6 border-t border-ink-700 pt-6"
        >
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
            Channel list order (sidebar)
          </h3>
          <div className="mb-3 flex flex-wrap gap-2">
            {CHANNEL_SORT_OPTIONS.map((opt) => (
              <Chip
                key={opt.value}
                active={settings.channelSort === opt.value}
                onClick={() => update({ channelSort: opt.value })}
              >
                {opt.label}
              </Chip>
            ))}
          </div>
          <div className="flex gap-2">
            {(["desc", "asc"] as const).map((dir) => (
              <Chip
                key={dir}
                active={settings.channelOrder === dir}
                onClick={() => update({ channelOrder: dir })}
              >
                {dir === "desc" ? "Descending" : "Ascending"}
              </Chip>
            ))}
          </div>
        </div>
      </Section>

      <Section
        anchor="youtube-history"
        title="YouTube history"
        hidden={!match(...YOUTUBE_HISTORY_TERMS)}
      >
        <YoutubeHistorySection />
      </Section>

      <Section
        anchor="subscriptions"
        title="Subscriptions"
        hidden={!match(...SUBSCRIPTION_TERMS)}
      >
        <SubscriptionsSection />
      </Section>

      <Section
        anchor="ask"
        title="Ask"
        hidden={
          !(helpChat.available && match(...HELP_DATA_TERMS)) &&
          !(can("manage_ask") && match(...ASK_CHANNEL_TERMS)) &&
          !(isAdmin && match(...ASK_READING_TERMS)) &&
          !(isAdmin && match(...ASK_LIMIT_TERMS))
        }
      >
        <div className="space-y-6">
          {helpChat.available && match(...HELP_DATA_TERMS) && (
            <div data-setting="help-data">
              <h3 className="text-sm font-medium text-gray-200">Use my data</h3>
              <p className="mb-2 text-xs text-muted">
                Downloads, library, watch history and playlists.
              </p>
              <HelpDataSection />
            </div>
          )}
          {isAdmin && match(...ASK_READING_TERMS) && <AskReadingSetting />}
          {can("manage_ask") && match(...ASK_CHANNEL_TERMS) && (
            <div data-setting="ask-channels">
              <h3 className="mb-2 text-sm font-medium text-gray-200">
                Channels Ask can answer from
              </h3>
              <AskChannelsSection />
            </div>
          )}
          {isAdmin && match(...ASK_LIMIT_TERMS) && <AskLimitSetting />}
          {isAdmin && (
            <p className="text-xs text-muted">
              <Link to="/settings?tab=ai" className="text-accent underline">
                AI models, video chat and summaries
              </Link>
            </p>
          )}
        </div>
      </Section>

      <Section
        anchor="downloads"
        title="Downloads"
        hidden={
          !canDownload ||
          !match(...DOWNLOAD_PREF_TERMS, ...(isAdmin ? COMPAT_TERMS : []))
        }
      >
        <div className="space-y-4">
          <SettingRow
            anchor="download-badge"
            title="Show active download count in navigation"
            hidden={!!q && !match("download count", "navigation", "badge")}
            control={
              <Toggle
                checked={settings.showDownloadNavBadge}
                onChange={() =>
                  update({
                    showDownloadNavBadge: !settings.showDownloadNavBadge,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="default-download-quality"
            title="Default quality"
            description="Automatic downloads have their own."
            hidden={!!q && !match("default quality", "resolution", "downloads")}
            control={
              <ThemedSelect
                aria-label="Default quality"
                value={settings.defaultDownloadPreset}
                options={DEFAULT_PRESET_OPTIONS}
                onChange={(value) => update({ defaultDownloadPreset: value })}
                className="w-full min-w-40 max-w-56"
              />
            }
          />
          <SettingRow
            anchor="normalize-volume"
            title="Normalize volume on download"
            hidden={!!q && !match("normalize volume", "loudness")}
            control={
              <Toggle
                checked={settings.normalizeVolumeOnDownload}
                onChange={() =>
                  update({
                    normalizeVolumeOnDownload:
                      !settings.normalizeVolumeOnDownload,
                  })
                }
              />
            }
          />
          {/* Server-wide: the codec every download uses and the library's H.264 copies. */}
          {isAdmin && (
            <div hidden={!!q && !match(...COMPAT_TERMS)}>
              <PlaybackCompatPicker
                mode={settings.downloadVideoCodec}
                onChange={(id) => update({ downloadVideoCodec: id })}
                copyResolution={settings.compatCopyResolution}
                onCopyResolutionChange={(v) =>
                  update({ compatCopyResolution: v })
                }
                stats={systemStats}
                showLibraryActions
              />
            </div>
          )}
        </div>
      </Section>

      <Section
        anchor="metadata"
        title="Search and Recommended"
        hidden={
          !isAdmin ||
          !match(
            "library metadata",
            "recommendations",
            "household",
            "discovery",
            "top comments",
            "replies",
            "resync",
            "thumbnails",
            "captions",
            "view counts",
            "index",
            "refresh automatically",
            "refresh interval",
            "youtube only",
            "youtube",
            "direct youtube search",
            "youtube video search",
            "channel search",
            "library search",
            "comments",
            ...MEDIA_SERVER_TERMS
          )
        }
      >
        <div className="space-y-6">
          <div className="space-y-4">
            <p className="text-xs text-muted">Searches are sent to YouTube.</p>
            <SettingRow
              anchor="youtube-channel-search"
              title="YouTube results in channel search"
              control={
                <div className="flex items-center gap-2">
                  <HelpTip text={DIRECT_YOUTUBE_SEARCH_TIP} />
                  <Toggle
                    checked={appSettings?.direct_youtube_search ?? true}
                    onChange={() =>
                      void saveCatalogSettings({
                        direct_youtube_search: !(
                          appSettings?.direct_youtube_search ?? true
                        ),
                      })
                    }
                  />
                </div>
              }
            />
            <SettingRow
              anchor="youtube-library-search"
              title="YouTube results in library search"
              control={
                <div className="flex items-center gap-2">
                  <HelpTip text={YOUTUBE_VIDEO_SEARCH_TIP} />
                  <Toggle
                    checked={appSettings?.youtube_video_search ?? true}
                    onChange={() =>
                      void saveCatalogSettings({
                        youtube_video_search: !(
                          appSettings?.youtube_video_search ?? true
                        ),
                      })
                    }
                  />
                </div>
              }
            />
            <SettingRow
              anchor="discovery"
              title="Recommended looks on YouTube"
              description="Needs YouTube results in library search."
              control={
                <div className="flex items-center gap-2">
                  <HelpTip text={DISCOVERY_TIP} />
                  <Toggle
                    checked={appSettings?.discovery_enabled ?? true}
                    onChange={() =>
                      void saveCatalogSettings({
                        discovery_enabled: !(
                          appSettings?.discovery_enabled ?? true
                        ),
                      })
                    }
                  />
                </div>
              }
            />
            <SettingRow
              anchor="discovery-household"
              title="Recommendations learn from the household"
              description="Nobody sees who watched what."
              control={
                <Toggle
                  checked={appSettings?.discovery_household ?? true}
                  onChange={() =>
                    void saveCatalogSettings({
                      discovery_household: !(
                        appSettings?.discovery_household ?? true
                      ),
                    })
                  }
                />
              }
            />
          </div>
          <CommentsSetting
            enabled={appSettings?.comments_enabled ?? true}
            onToggle={(on) =>
              void saveCatalogSettings({ comments_enabled: on })
            }
            showError={showError}
            showToast={showToast}
          />
          <div className="space-y-4 border-t border-ink-700 pt-6">
            <h3 className={SUBHEAD}>Metadata</h3>
            <div>
              <label
                htmlFor="settings-metadata-interval"
                className="mb-1 flex items-center gap-1.5 text-xs text-muted"
              >
                Refresh automatically every
                <HelpTip text={METADATA_INTERVAL_TIP} />
              </label>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  id="settings-metadata-interval"
                  type="number"
                  min={1}
                  max={168}
                  value={syncIntervalInput}
                  onChange={(e) => setSyncIntervalInput(e.target.value)}
                  onBlur={() => {
                    const n = parseInt(syncIntervalInput, 10);
                    if (isNaN(n)) {
                      setSyncIntervalInput(
                        String(appSettings?.metadata_sync_interval_hours ?? 24)
                      );
                      return;
                    }
                    const clamped = Math.max(1, Math.min(168, n));
                    setSyncIntervalInput(String(clamped));
                    if (
                      clamped !==
                      (appSettings?.metadata_sync_interval_hours ?? 24)
                    ) {
                      void saveCatalogSettings({
                        metadata_sync_interval_hours: clamped,
                      });
                    }
                  }}
                  className={INPUT_COMPACT}
                />
                <span className="text-sm text-gray-400">hours</span>
              </div>
            </div>
            <div>
              <p
                id="settings-resync-what"
                className="mb-1.5 text-xs text-muted"
              >
                What to resync
              </p>
              <div
                role="group"
                aria-labelledby="settings-resync-what"
                className="mb-3 flex flex-wrap gap-2"
              >
                {(
                  [
                    ["all", "Everything"],
                    ["views", "Views"],
                    ["thumbnails", "Thumbnails"],
                    ["captions", "Captions"],
                    ["titles_descriptions", "Titles & descriptions"],
                  ] as const
                ).map(([value, label]) => (
                  <Chip
                    key={value}
                    active={
                      value === "all"
                        ? metadataSyncFields.includes("all")
                        : metadataSyncFields.includes(value) &&
                          !metadataSyncFields.includes("all")
                    }
                    onClick={() => toggleSyncField(value)}
                    className="py-1.5!"
                  >
                    {label}
                  </Chip>
                ))}
              </div>
              <button
                onClick={resyncAllMetadata}
                disabled={metadataSyncing}
                className={PANEL_BTN}
              >
                {metadataSyncing ? "Syncing…" : "Resync metadata"}
              </button>
              {metadataSyncing && metadataSyncStatus && (
                <div className="mt-3 rounded-lg border border-ink-700 bg-ink-950/60 px-3 py-2 text-xs text-gray-400">
                  <p>
                    {metadataSyncStatus.done + metadataSyncStatus.failed}/
                    {metadataSyncStatus.total}
                    {metadataSyncStatus.current_title
                      ? ` — ${metadataSyncStatus.current_title}`
                      : ""}
                  </p>
                  {metadataSyncStatus.last_error && (
                    <p className="mt-1 text-danger">
                      {metadataSyncStatus.last_error}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>
          <div hidden={!!q && !match(...MEDIA_SERVER_TERMS)}>
            <MediaServerFiles
              enabled={appSettings?.media_server_sidecars ?? false}
              onToggle={(on) => void saveMediaSidecars(on)}
              onRemove={() => void removeMediaSidecars()}
            />
          </div>
        </div>
      </Section>

      <Section
        anchor="video-lists"
        hidden={!isAdmin || !match(...VIDEO_LIST_TERMS)}
      >
        <Fold
          label="Advanced"
          open={listsShown}
          onToggle={() => setListsOpen(!listsShown)}
        >
          <div className="space-y-4">
            <SettingRow
              title="Keep a list of each channel’s uploads"
              control={
                <div className="flex items-center gap-2">
                  <HelpTip text={CATALOG_INDEX_TIP} />
                  <Toggle
                    checked={appSettings?.channel_catalog_enabled ?? true}
                    onChange={() =>
                      void saveCatalogSettings({
                        channel_catalog_enabled: !(
                          appSettings?.channel_catalog_enabled ?? true
                        ),
                      })
                    }
                  />
                </div>
              }
            />
            <div>
              <label
                htmlFor="settings-catalog-max"
                className="mb-1 flex items-center gap-1.5 text-xs text-muted"
              >
                Max listed videos per channel
                <HelpTip text={CATALOG_MAX_TIP} />
              </label>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  id="settings-catalog-max"
                  type="number"
                  min={100}
                  max={5000}
                  step={100}
                  value={catalogMaxInput}
                  onChange={(e) => setCatalogMaxInput(e.target.value)}
                  onBlur={() => {
                    const n = parseInt(catalogMaxInput, 10);
                    if (isNaN(n)) {
                      setCatalogMaxInput(
                        String(appSettings?.channel_catalog_max_videos ?? 1000)
                      );
                      return;
                    }
                    const clamped = Math.max(100, Math.min(5000, n));
                    setCatalogMaxInput(String(clamped));
                    if (
                      clamped !==
                      (appSettings?.channel_catalog_max_videos ?? 1000)
                    ) {
                      void saveCatalogSettings({
                        channel_catalog_max_videos: clamped,
                      });
                    }
                  }}
                  className={INPUT_COMPACT}
                />
                <span className="text-xs text-muted">100–5000</span>
              </div>
              {parseInt(catalogMaxInput, 10) > 1000 && (
                <p className="mt-1.5 text-xs text-warning">
                  Long lists can slow other YouTube work.
                </p>
              )}
            </div>
          </div>
        </Fold>
      </Section>

      <TrashSection />
    </>
  );
}
