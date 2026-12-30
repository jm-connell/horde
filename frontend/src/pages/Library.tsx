import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import ChannelFeed from "../components/ChannelFeed";
import GettingStarted from "../components/GettingStarted";
import MemberWelcome from "../components/MemberWelcome";
import ContinueWatchingRow from "../components/ContinueWatchingRow";
import { isYoutubeChannelUrl } from "../components/channelFeedYoutubeSearch";
import { HttpsNotice } from "../components/HttpsHelp";
import LibraryBulkBar from "../components/LibraryBulkBar";
import LoadingIndicator from "../components/LoadingIndicator";
import DiscoverHome from "../components/DiscoverHome";
import { useAuth } from "../context/AuthContext";
import { useAskPageChannel } from "../context/HelpChatContext";
import { useHomeReset } from "../context/HomeResetContext";
import { useSearch } from "../context/SearchContext";
import { useDownloads } from "../context/DownloadContext";
import { useToast } from "../context/ToastContext";
import {
  useContinueWatchingDismiss,
  useContinueYoutubeDismiss,
} from "../hooks/useContinueWatchingDismiss";
import { useBackToClose } from "../hooks/useBackToClose";
import { useSettings } from "../hooks/useSettings";
import { useOfflineMode } from "../offline/hooks";
import { allowsVideo } from "../offline/limits";
import { useChannelLive, useFollows } from "../queries/follows";
import { useContinueStreams, useContinueYoutube } from "../queries/history";
import { usePrefetchDiscover } from "../queries/discover";
import { OfflinePage } from "./lazy";
import ChannelControls from "./library/ChannelControls";
import { withSubscribedChannels } from "./library/sidebarChannels";
import ChannelHeader from "./library/ChannelHeader";
import ChannelSettingsSheet from "./library/channelSettings/ChannelSettingsSheet";
import {
  settingsSectionFromUrl,
  type ChannelSettingsSection,
} from "./library/channelSettings/channelSettingsText";
import HomeControls from "./library/HomeControls";
import LibraryGrid, { type LibraryGridOptions } from "./library/LibraryGrid";
import LibraryHeader from "./library/LibraryHeader";
import LibraryLoadError from "./library/LibraryLoadError";
import LibrarySidebar, { SidebarExpandButton } from "./library/LibrarySidebar";
import { QueueBottomDock, QueueSidePanel } from "./library/QueueDock";
import SearchResults from "./library/SearchResults";
import TagDrawer from "./library/TagDrawer";
import { useBulkSelection } from "./library/bulkSelection";
import { useBulkActions } from "./library/useBulkActions";
import { useChannelCatalog } from "./library/useChannelCatalog";
import { useChannelFeedControls } from "./library/useChannelFeedControls";
import { useChannelNavigation } from "./library/useChannelNavigation";
import { useGlobalSearch } from "./library/useGlobalSearch";
import { useHomeTab } from "./library/useHomeTab";
import { useLibraryLists } from "./library/useLibraryLists";
import { useLibraryQuery } from "./library/useLibraryQuery";
import { useLibraryRefresh } from "./library/useLibraryRefresh";
import { useQueueDock } from "./library/useQueueDock";
import { useSidebar } from "./library/useSidebar";
import { useTagDrawer } from "./library/useTagDrawer";

function OnlineLibrary() {
  const [settings, update] = useSettings();
  const { search } = useSearch();
  const [showAllChannels, setShowAllChannels] = useState(false);

  const {
    activeChannel,
    setActiveChannel,
    activeTag,
    setActiveTag,
    missingOnly,
    clearMissing,
    sort,
    order,
    debouncedSearch,
    leaveSearch,
    mainFilters,
    handleSortChange,
    toggleOrder,
  } = useLibraryQuery(settings, update);
  const searching = Boolean(search.trim() || debouncedSearch);
  const { homeTab, setHomeTab } = useHomeTab(searching);

  const isHome = !activeChannel && !activeTag && !missingOnly;
  // On the Library tab, load Recommended ahead so it opens at once.
  usePrefetchDiscover(isHome && homeTab === "library" && !searching);
  const onChannelPage = Boolean(activeChannel);
  // Recommended works without AI (ranked from the watch history).
  const showHomeTabs = isHome;
  // Recommended renders its own data and order.
  const onRecommendedTab = showHomeTabs && homeTab === "recommended";

  const { refreshKey, refreshLibrary, reloadChannels } =
    useLibraryRefresh(mainFilters);
  const {
    videos,
    loading,
    failed: libraryFailed,
    retrying: libraryRetrying,
    retry: retryLibrary,
    searchSettled,
    otherVideos,
    continueWatching,
    channels,
    channelsLoading,
    tags,
  } = useLibraryLists({
    mainFilters,
    debouncedSearch,
    activeChannel,
    // The Recommended tab renders its own data.
    skipLibrary: onRecommendedTab && !debouncedSearch,
    channelSort: settings.channelSort,
    channelOrder: settings.channelOrder,
  });
  const tagDrawer = useTagDrawer(tags, activeTag, activeChannel);
  const { hasTags, showTags, setShowTags } = tagDrawer;

  // Select mode picks across every card shown, in the order shown: a search
  // reports its own order (mixed results are not matches-then-rest).
  const [searchOrder, setSearchOrder] = useState<number[] | null>(null);
  const selectableIds = useMemo(
    () =>
      debouncedSearch
        ? (searchOrder ?? [...videos, ...otherVideos].map((v) => v.id))
        : videos.map((v) => v.id),
    [debouncedSearch, searchOrder, videos, otherVideos]
  );
  const selection = useBulkSelection(selectableIds);
  // Back ends select mode before it leaves the page. (A channel page and
  // Recommended show no more of it than the bar of what is selected.)
  useBackToClose(
    selection.selectMode &&
      (selection.selectedIds.size > 0 || !(onChannelPage || onRecommendedTab)),
    selection.exit
  );
  const bulkBar = useBulkActions({
    selectedIds: selection.selectedIds,
    videos,
    exitSelectMode: selection.exit,
    refreshLibrary,
  });
  // The logo and Home ask for the base home page. Their link drops the channel;
  // the tag, the tag drawer and select mode are dropped here.
  // The home tab is a saved choice, so Recommended stays put.
  const { resetKey: homeResetKey } = useHomeReset();
  const seenHomeReset = useRef(homeResetKey);
  const { exit: exitSelection } = selection;
  useEffect(() => {
    if (seenHomeReset.current === homeResetKey) return;
    seenHomeReset.current = homeResetKey;
    setActiveTag(null);
    setShowTags(false);
    setShowAllChannels(false);
    exitSelection();
  }, [homeResetKey, setActiveTag, setShowTags, exitSelection]);

  const globalSearch = useGlobalSearch({
    debouncedSearch,
    activeChannel,
    refreshKey,
    videos,
    otherVideos,
  });

  const sidebar = useSidebar(settings, update);
  const channelNav = useChannelNavigation({
    activeChannel,
    setActiveChannel,
    setActiveTag,
    update,
    afterNavigate: () => {
      if (sidebar.narrowViewport) sidebar.closeSidebar();
    },
    reloadChannels,
  });
  // Subscribed channels are listed too, before their first download.
  const { follows } = useFollows();
  // Parental controls: the list has the channels a limited account may watch,
  // and one opened from a video goes by its address, as on the server. Of any
  // other nothing is asked for; the page only says so.
  const limits = useAuth().user?.allowed_channels ?? null;
  const forbidden =
    activeChannel !== null &&
    !channels.some((c) => c.channel === activeChannel) &&
    !allowsVideo(limits, {
      channel: activeChannel,
      channel_url: channelNav.channelUrlOverrides[activeChannel] ?? null,
    });
  const activeChannelUrl = useMemo(() => {
    if (!activeChannel || forbidden) return null;
    const followedByName = follows.filter(
      (f) =>
        f.channel_name &&
        f.channel_name.toLowerCase() === activeChannel.toLowerCase()
    );
    return (
      channels.find((c) => c.channel === activeChannel)?.channel_url ??
      channelNav.channelUrlOverrides[activeChannel] ??
      // Subscribed channels with no library videos otherwise have no known
      // URL, so the channel page says the feed is unavailable. Two channels can
      // share a display name, so only a unique name match is taken.
      (followedByName.length === 1 ? followedByName[0]?.channel_url : null) ??
      null
    );
  }, [
    activeChannel,
    forbidden,
    channels,
    channelNav.channelUrlOverrides,
    follows,
  ]);
  const sidebarChannels = useMemo(
    () => withSubscribedChannels(channels, follows),
    [channels, follows]
  );
  const catalog = useChannelCatalog(activeChannel, activeChannelUrl);
  // On a channel page the chat answers questions about it from Ask.
  useAskPageChannel("/", activeChannelUrl, activeChannel);
  const activeChannelStat = useMemo(
    () => channels.find((c) => c.channel === activeChannel) ?? null,
    [channels, activeChannel]
  );
  // The channel settings sheet: closed (undefined), open at the top (null) or
  // at one section. A different channel closes it.
  // ?settings=<section> (from Subscriptions) opens it once, then leaves the URL.
  const [settingsSheet, setSettingsSheet] = useState<
    ChannelSettingsSection | null | undefined
  >(() => settingsSectionFromUrl(window.location.search));
  const [urlParams, setUrlParams] = useSearchParams();
  useEffect(() => {
    if (!urlParams.has("settings")) return;
    const next = new URLSearchParams(urlParams);
    next.delete("settings");
    setUrlParams(next, { replace: true });
  }, [urlParams, setUrlParams]);
  const sheetChannel = useRef(activeChannel);
  useEffect(() => {
    if (sheetChannel.current === activeChannel) return;
    sheetChannel.current = activeChannel;
    setSettingsSheet(undefined);
  }, [activeChannel]);
  const feed = useChannelFeedControls(activeChannel);
  const channelLive = useChannelLive(
    onChannelPage && isYoutubeChannelUrl(activeChannelUrl)
      ? activeChannelUrl
      : null
  );

  const { dismiss, dismissAll, isDismissed } = useContinueWatchingDismiss();
  const visibleContinueWatching = useMemo(
    () => continueWatching.filter((v) => !isDismissed(v.id)),
    [continueWatching, isDismissed]
  );
  // Recommended's row also carries what is not in the library: streams left
  // part-way, then videos watched on YouTube lately (the import). The Library
  // tab shows library videos only.
  const { dismissedYoutube, dismissYoutube } = useContinueYoutubeDismiss();
  const continueRemote = settings.showContinueWatching && onRecommendedTab;
  const streamsLeft = useContinueStreams(continueRemote).data;
  const youtubeRecent = useContinueYoutube(continueRemote).data;
  const continueStreams = useMemo(
    () =>
      continueRemote
        ? (streamsLeft?.items ?? []).filter(
            (e) => !dismissedYoutube.has(e.id ?? e.url)
          )
        : [],
    [continueRemote, streamsLeft, dismissedYoutube]
  );
  const continueYoutube = useMemo(() => {
    if (!continueRemote) return [];
    const streamed = new Set(continueStreams.map((e) => e.id ?? e.url));
    return (youtubeRecent?.items ?? []).filter((e) => {
      const key = e.id ?? e.url;
      return !dismissedYoutube.has(key) && !streamed.has(key);
    });
  }, [continueRemote, youtubeRecent, continueStreams, dismissedYoutube]);
  const { submitDownload } = useDownloads();
  const { showToast, showError } = useToast();
  const showContinueRow =
    settings.showContinueWatching &&
    !activeChannel &&
    !activeTag &&
    !missingOnly &&
    !debouncedSearch &&
    visibleContinueWatching.length +
      continueStreams.length +
      continueYoutube.length >
      0;

  const queueDock = useQueueDock({
    selectMode: selection.selectMode,
    sidebarCollapsed: sidebar.sidebarCollapsed,
    videoCount: videos.length,
    showContinueRow,
    loading,
  });

  // The same object while nothing in it changes: this page renders at each
  // letter typed in the search bar, and the cards must not.
  const { sidebarCollapsed } = sidebar;
  const { selectMode, selectedIds, toggle } = selection;
  const showProgress = settings.showProgressOnAllVideos;
  const grid = useMemo<LibraryGridOptions>(
    () => ({
      sidebarCollapsed,
      showViewCount: sort === "view_count",
      showProgress,
      selectMode,
      selectedIds,
      onToggle: toggle,
    }),
    [sidebarCollapsed, sort, showProgress, selectMode, selectedIds, toggle]
  );

  const headline = activeChannel
    ? activeChannel
    : activeTag
      ? `#${activeTag}`
      : missingOnly
        ? "Library"
        : "Home";

  // First in whichever header the page has.
  const expandChannels = sidebarCollapsed && (
    <SidebarExpandButton
      buttonRef={sidebar.expandRef}
      hidden={sidebar.sidebarOverlayOpen}
      onClick={sidebar.openSidebar}
    />
  );

  return (
    <div className={`flex gap-6${queueDock.dockedBottom ? " pb-4" : ""}`}>
      {queueDock.showQueuePanel && !queueDock.queueDockedBottom && (
        <QueueSidePanel />
      )}
      <LibrarySidebar
        channels={sidebarChannels}
        activeChannel={activeChannel}
        channelSort={settings.channelSort}
        sidebarCollapsed={sidebar.sidebarCollapsed}
        narrowViewport={sidebar.narrowViewport}
        overlayOpen={sidebar.sidebarOverlayOpen}
        overlayVisible={sidebar.sidebarOverlayVisible}
        showAllChannels={showAllChannels}
        onToggleShowAll={() => setShowAllChannels((v) => !v)}
        onSelectChannel={channelNav.selectChannel}
        onSelectRemoteChannel={channelNav.selectRemoteChannel}
        collapseRef={sidebar.collapseRef}
        onClose={sidebar.closeSidebar}
      />

      <div
        ref={queueDock.mainContentRef}
        data-skip-target
        tabIndex={-1}
        className="min-w-0 flex-1 outline-hidden"
      >
        {forbidden ? (
          <div className="mb-4 flex items-center gap-3">
            {expandChannels}
            <h1 className="truncate text-2xl font-bold text-gray-100">
              {activeChannel}
            </h1>
          </div>
        ) : onChannelPage && activeChannel ? (
          <>
            <ChannelHeader
              leading={expandChannels}
              channel={activeChannel}
              channelUrl={activeChannelUrl}
              stat={activeChannelStat}
              autodownload={catalog.autodownload}
              onOpenSettings={setSettingsSheet}
            />
            <ChannelControls
              channelUrl={activeChannelUrl}
              channelTab={feed.channelTab}
              onChannelTab={feed.setChannelTab}
              feedSearch={feed.feedSearch}
              onFeedSearch={feed.setFeedSearch}
              feedSort={feed.feedSort}
              onFeedSort={feed.setFeedSort}
              feedOrder={feed.feedOrder}
              onToggleFeedOrder={feed.toggleFeedOrder}
              feedLayout={feed.feedLayout}
              onFeedLayout={feed.setFeedLayout}
              showUndownloaded={settings.showUndownloadedOnChannel}
              onToggleUndownloaded={() =>
                update({
                  showUndownloadedOnChannel:
                    !settings.showUndownloadedOnChannel,
                })
              }
              catalogProgress={catalog.catalogProgress}
              youtubePrefSaving={catalog.youtubePrefSaving}
              onToggleYoutubeSearch={(value) =>
                void catalog.setChannelYoutubeSearch(value)
              }
              hasTags={hasTags}
              showTags={showTags}
              onToggleTags={() => setShowTags((s) => !s)}
            />
          </>
        ) : (
          <LibraryHeader
            leading={expandChannels}
            headline={headline}
            isHome={isHome}
            showHomeTabs={showHomeTabs}
            homeTab={homeTab}
            missingOnly={missingOnly}
            onClearMissing={clearMissing}
            onHomeTab={(tab) => {
              // During a search the library's results show; picking a tab
              // means leaving the search for that tab.
              if (searching) leaveSearch();
              setHomeTab(tab);
            }}
            settings={settings}
          >
            <HomeControls
              sort={sort}
              order={order}
              onSortChange={handleSortChange}
              onToggleOrder={toggleOrder}
              showSort={!onRecommendedTab}
              showTagsButton={!isHome && !onRecommendedTab && hasTags}
              showTags={showTags}
              onToggleTags={() => setShowTags((s) => !s)}
              showSelect={!onRecommendedTab}
              selectMode={selection.selectMode}
              onToggleSelect={
                selection.selectMode ? selection.exit : selection.enter
              }
            />
          </LibraryHeader>
        )}

        {!onRecommendedTab && (activeTag || hasTags) && (
          <TagDrawer
            activeTag={activeTag}
            isHome={isHome}
            onChannelPage={onChannelPage}
            hasTags={hasTags}
            showTags={showTags}
            visibleTags={tagDrawer.visibleTags}
            hiddenTagCount={tagDrawer.hiddenTagCount}
            onToggleTags={() => setShowTags((s) => !s)}
            onSelectTag={setActiveTag}
            onShowAllTags={() => tagDrawer.setShowAllTags(true)}
          />
        )}

        {onChannelPage && feed.feedSort === "popular" && (
          <p className="mb-4 text-xs text-muted">
            Popularity is based on loaded videos, not full channel history
            (YouTube limitation).
          </p>
        )}

        {showContinueRow && !onChannelPage && (
          <ContinueWatchingRow
            videos={visibleContinueWatching}
            streams={continueStreams}
            youtube={continueYoutube}
            showProgress={settings.showProgressOnContinueWatching}
            onDismiss={dismiss}
            onDismissAll={dismissAll}
            onDismissYoutube={dismissYoutube}
            onDownloadYoutube={(e) =>
              void submitDownload(e.url, settings.defaultDownloadPreset, {
                title: e.title ?? undefined,
                channel: e.channel ?? "Unknown channel",
              })
                .then(() => showToast("Download queued"))
                .catch((err: unknown) =>
                  showError(
                    err instanceof Error
                      ? err.message
                      : "Could not start download"
                  )
                )
            }
          />
        )}

        {isHome && !debouncedSearch && <MemberWelcome />}
        <div
          key={onChannelPage ? "feed" : onRecommendedTab ? homeTab : "library"}
          className="page-shell page-shell--animate"
          {...(showHomeTabs && {
            id: "home-panel",
            role: "tabpanel",
            "aria-labelledby": `home-tab-${homeTab}`,
          })}
        >
          {forbidden ? (
            channelsLoading ? (
              <LoadingIndicator />
            ) : (
              <div className="py-20 text-center text-muted">
                <p className="text-lg">This channel is not one you can watch</p>
                <p className="mt-1 text-sm">
                  The channels chosen for your account are on Home.
                </p>
              </div>
            )
          ) : onChannelPage ? (
            <ChannelFeed
              channel={activeChannel!}
              channelUrl={activeChannelUrl}
              channels={channels}
              feedSearch={feed.feedSearch}
              feedSort={feed.feedSort}
              feedOrder={feed.feedOrder}
              feedLayout={feed.feedLayout}
              showUndownloaded={settings.showUndownloadedOnChannel}
              tab={feed.channelTab}
              liveEntries={channelLive.entries}
              liveViewers={channelLive.viewers}
              catalogIndexing={Boolean(catalog.catalogProgress?.indexing)}
              queueDockedBottom={queueDock.dockedBottom}
              sidebarCollapsed={sidebar.sidebarCollapsed}
              directYoutubeSearch={
                catalog.catalogProgress?.youtubeSearchEffective ?? true
              }
            />
          ) : onRecommendedTab && !debouncedSearch ? (
            <DiscoverHome
              sidebarCollapsed={sidebar.sidebarCollapsed}
              onChannelClick={channelNav.openFeedChannel}
            />
          ) : loading ? (
            <LoadingIndicator />
          ) : libraryFailed ? (
            <LibraryLoadError
              retrying={libraryRetrying}
              onRetry={retryLibrary}
            />
          ) : !debouncedSearch && videos.length === 0 && missingOnly ? (
            <div className="py-20 text-center text-muted">
              <p className="text-lg">Every video's file is on disk.</p>
            </div>
          ) : !debouncedSearch && videos.length === 0 && !activeTag ? (
            limits ? (
              <div className="py-20 text-center text-muted">
                <p className="text-lg">No saved videos yet</p>
                <Link
                  to="/subscriptions"
                  className="mt-1 inline-block text-sm text-accent hover:underline"
                >
                  Your channels
                </Link>
              </div>
            ) : (
              <GettingStarted />
            )
          ) : !debouncedSearch && videos.length === 0 ? (
            <div className="py-20 text-center text-muted">
              <p className="text-lg">No videos with this tag.</p>
            </div>
          ) : debouncedSearch ? (
            <SearchResults
              query={debouncedSearch}
              videos={videos}
              otherVideos={otherVideos}
              librarySettled={searchSettled}
              onSelectableOrder={setSearchOrder}
              global={globalSearch}
              grid={grid}
              onChannelClick={channelNav.openFeedChannel}
            />
          ) : (
            <LibraryGrid
              videos={videos}
              searchQuery={debouncedSearch}
              options={grid}
            />
          )}
        </div>

        {selection.selectMode && selection.selectedIds.size > 0 && (
          <LibraryBulkBar {...bulkBar} />
        )}
      </div>

      {queueDock.dockedBottom && (
        <QueueBottomDock viewportWidth={sidebar.viewportWidth} />
      )}
      {settingsSheet !== undefined && activeChannel && (
        <ChannelSettingsSheet
          channel={activeChannel}
          channelUrl={activeChannelUrl}
          section={settingsSheet}
          catalog={catalog}
          onRename={(next) => channelNav.renameChannel(activeChannel, next)}
          onClose={() => setSettingsSheet(undefined)}
        />
      )}
    </div>
  );
}

export default function Library() {
  const offline = useOfflineMode();
  if (offline)
    return (
      <Suspense fallback={<LoadingIndicator label="Loading" />}>
        <OfflinePage embedded />
      </Suspense>
    );
  return (
    <>
      <HttpsNotice />
      <OnlineLibrary />
    </>
  );
}
