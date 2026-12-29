import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import {
  Link,
  useLocation,
  useParams,
  useSearchParams,
} from "react-router-dom";
import LoadingIndicator from "../components/LoadingIndicator";
import {
  usePlaybackActions,
  usePlaybackLayout,
  usePlaybackSession,
} from "../context/PlaybackContext";
import { useIsMobile } from "../hooks/useIsMobile";
import { useMediaQuery } from "../hooks/useMediaQuery";
import {
  PLAYER_ASIDE_QUERY,
  besidePictureOnDesktop,
} from "../components/player/playerAside";
import { useSettings } from "../hooks/useSettings";
import { useAuth } from "../context/AuthContext";
import { useAskPageChannel, useAskPageVideo } from "../context/HelpChatContext";
import { extractYouTubeId } from "../hooks/useSponsorBlock";
import ClipPanel from "./watch/ClipPanel";
import ChatReplayPanel, {
  type ChatMove,
  ShowChatBar,
  Unfold,
} from "./watch/chatReplay/ChatReplayPanel";
import { chatPlacement, chatTarget } from "./watch/chatReplay/model";
import { useChatReplay } from "./watch/chatReplay/useChatReplay";
import { useLiveChat } from "./watch/chatReplay/useLiveChat";
import { useHeldOn, useLeaving } from "./watch/chatReplay/usePresence";
import MissingFilePanel from "./watch/MissingFilePanel";
import {
  EditDetails,
  LibraryButtons,
  StreamButtons,
} from "./watch/WatchActions";
import WatchInfoPanels from "./watch/WatchInfoPanels";
import WatchPlayerSection from "./watch/WatchPlayerSection";
import TheaterRelated from "./watch/TheaterRelated";
import { RelatedGrid, RelatedMore, WatchSidebar } from "./watch/WatchSidebar";
import { relatedCards } from "./watch/relatedCards";
import { libraryRelatedItems, streamRelatedItems } from "./watch/relatedItems";
import { useRelatedFeed } from "./watch/useRelatedFeed";
import { useStreamDownload } from "./watch/useStreamDownload";
import { useStreamStarted } from "./watch/useStreamStarted";
import { useWatchActions } from "./watch/useWatchActions";
import { useWatchAi } from "./watch/useWatchAi";
import { useWatchVideo } from "./watch/useWatchVideo";
import { button } from "../components/buttons";
import { ArrowIcon } from "../components/icons";

/**
 * The watch page: a library video (`/watch/:id`) or a not-yet-downloaded
 * stream (`/watch?url=`). The player itself lives in PlaybackContext and is
 * docked into this page; the pieces around it are in `./watch/`.
 */
/** A click the keyboard made (Enter or Space on a button): no pointer, no
 * count. */
function fromKeyboard(e?: { detail: number }): boolean {
  return e?.detail === 0;
}

/** The keyboard focus is on an element matching `selector`. */
function hasFocus(selector: string): boolean {
  const el = document.activeElement;
  return el instanceof HTMLElement && el.matches(selector);
}

/** `?t=` in whole seconds (Ask references link straight to a moment). */
function parseStartParam(raw: string | null): number | null {
  if (raw == null || raw === "") return null;
  const sec = Number(raw);
  return Number.isFinite(sec) && sec >= 0 ? Math.floor(sec) : null;
}

export default function Watch() {
  const { id } = useParams();
  const [searchParams] = useSearchParams();
  const libraryId = id ? Number(id) : NaN;
  const streamUrlParam = (searchParams.get("url") || "").trim();
  const channelParam = (searchParams.get("channel") || "").trim();
  const startParam = parseStartParam(searchParams.get("t"));
  const [settings, updateSettings] = useSettings();
  const isMobile = useIsMobile();
  const { mode, queue, fileMissingId } = usePlaybackSession();

  const libraryValid = Number.isFinite(libraryId) && libraryId !== 0;
  const { source, setSource, loading, error, retry, setVideo } = useWatchVideo({
    libraryId,
    libraryValid,
    streamUrlParam,
    channelParam,
    startParam,
  });
  // What a stream does not need to start waits until it has (see the hook).
  const streamStarted = useStreamStarted(source);
  const streamDownload = useStreamDownload({
    source,
    setSource,
    streamUrlParam,
    libraryValid,
    channelParam,
    streamStarted,
  });
  const loaded = source?.kind === "library" ? source.video : null;
  // Its file turned out to be gone as it was to play: from here on the page
  // treats it like one restored without its file.
  const fileMissing = loaded != null && loaded.id === fileMissingId;
  const video = useMemo(
    () =>
      loaded && fileMissing
        ? { ...loaded, status: "missing" as const }
        : loaded,
    [loaded, fileMissing]
  );
  const actions = useWatchActions({ video, setSource });
  // The chat answers questions about this video from its channel (Ask).
  const location = useLocation();
  const streamMeta = source?.kind === "stream" ? source.meta : null;
  useAskPageChannel(
    location.pathname,
    video?.channel_url ?? streamMeta?.channel_url,
    video?.channel ?? streamMeta?.channel,
    (video?.source_url ? extractYouTubeId(video.source_url, "") : null) ||
      streamMeta?.id ||
      null
  );
  const { can } = useAuth();
  // Live and past broadcasts can be clipped, and downloaded YouTube videos
  // (the clip comes from YouTube; the library file shares its timeline).
  const clip = !can("download")
    ? null
    : video
      ? video.source_url && extractYouTubeId(video.source_url, "")
        ? { url: video.source_url, title: video.title, live: false }
        : null
      : source &&
          source.kind !== "library" &&
          (source.meta.is_live || source.meta.was_live)
        ? {
            url: source.meta.source_url ?? source.url,
            title: source.meta.title ?? null,
            live: Boolean(source.meta.is_live),
          }
        : null;
  // The stream the clip picker is open for (closed on another stream).
  const [clipOpenFor, setClipOpenFor] = useState<string | null>(null);
  const clipOpen = clip != null && clipOpenFor === clip.url;
  const openClip = clip
    ? () => {
        setClipOpenFor(clip.url);
        // Back up to the video: the clip is picked while watching it.
        window.scrollTo({
          top: 0,
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
            .matches
            ? "auto"
            : "smooth",
        });
      }
    : undefined;
  const ai = useWatchAi(source, setVideo);
  // Ask answers questions on this page from this video.
  useAskPageVideo(location.pathname, ai.askVideo);
  const related = useRelatedFeed(
    video,
    source?.kind === "stream" && streamStarted ? source.url : undefined
  );
  const relatedItems = useMemo(
    () => [
      ...libraryRelatedItems(related.videos, settings.showCardDates),
      ...streamRelatedItems(related.entries),
    ],
    [related.videos, related.entries, settings.showCardDates]
  );

  // A past stream's live chat replay, read from YouTube as playback goes.
  const { getCurrentPosition, getStreamPosition, getStreamBehindLive } =
    usePlaybackActions();
  const { playerAside } = usePlaybackLayout();
  const chatFor = source ? chatTarget(source) : null;
  // Read on while the panel closes, so it leaves with its messages.
  const chatKept = useHeldOn(settings.showChatReplay);
  const chatId = chatKept && chatFor ? chatFor.youtubeId : null;
  const replayChat = useChatReplay(
    chatFor?.live ? null : chatId,
    source?.kind === "library" ? getCurrentPosition : getStreamPosition
  );
  // A broadcast that is live now: its live chat, at the moment being watched.
  const liveChat = useLiveChat(
    chatFor?.live ? chatId : null,
    getStreamBehindLive,
    getStreamPosition
  );
  const chat = chatFor?.live ? liveChat : replayChat;
  const landscape = useMediaQuery("(orientation: landscape)");
  const wideScreen = useMediaQuery("(min-width: 1280px)");
  const asideWide = useMediaQuery(PLAYER_ASIDE_QUERY);
  const chatLayout = {
    isMobile,
    landscape,
    // Theater and fit window: the player keeps room beside the picture.
    besidePlayer: !isMobile && besidePictureOnDesktop(mode, asideWide),
    wide: wideScreen && mode === "standard",
    fitWindow: mode === "windowed",
  };
  const chatBelow = settings.chatPosition === "below";
  const chatPlace = chatPlacement({ ...chatLayout, below: chatBelow });
  // Fullscreen hides the page: chat can only be beside the picture then.
  const [fullscreen, setFullscreen] = useState(
    () => document.fullscreenElement != null
  );
  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement != null);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);
  // Moving or hiding the chat takes its button away: the button that takes
  // its place gets the keyboard focus when the pressed one had it, and only
  // one the viewer can see. Hidden beside the picture (theater, fit window,
  // fullscreen) that is the arrow on the picture, never the page's own
  // "Show live chat" under a fit window or fullscreen. Asked for here, taken
  // as the change renders, and dropped if nothing took it (the effect after
  // the opener's, below).
  const focusAfterMove = useRef(false);
  const focusBarAfterHide = useRef(false);
  const focusArrowAfterHide = useRef(false);
  // Moved, hidden or shown from the keyboard: that change is made at once,
  // with no fold or slide (DESIGN.md: keyboard actions are not animated).
  // Set with the change, cleared once it has rendered.
  const [chatStill, setChatStill] = useState(false);
  useEffect(() => {
    if (chatStill) setChatStill(false);
  }, [chatStill]);
  // The panel can switch beside / under where the other choice puts it
  // somewhere else in this layout (fullscreen has one place for it).
  const chatMove: ChatMove | undefined =
    fullscreen ||
    chatPlacement({ ...chatLayout, below: !chatBelow }) === chatPlace
      ? undefined
      : {
          below: chatBelow,
          focus: focusAfterMove,
          onMove: (e) => {
            focusAfterMove.current = hasFocus("[data-chat-move]");
            setChatStill(fromKeyboard(e));
            updateSettings({ chatPosition: chatBelow ? "beside" : "below" });
          },
        };
  const chatHidden =
    chatFor != null && chatFor.known && !settings.showChatReplay;
  const showChat = useCallback(
    (e?: { detail: number }) => {
      setChatStill(fromKeyboard(e));
      updateSettings({ showChatReplay: true });
    },
    [updateSettings]
  );
  // Shown once it has something to show; a library video not yet known to be
  // a stream waits for the server's answer, so other videos never shift.
  const chatReady =
    chatFor != null &&
    chatKept &&
    (chat.status === "ok" ||
      ((chat.status === "error" || chat.status === "loading") &&
        chatFor.known));
  const chatShown = chatReady && settings.showChatReplay;
  // Where on the page the chat is open, and where one is leaving (hidden, or
  // moved: beside / under, theater, a resize), so it can fold away.
  const pageChatAt =
    chatShown && (chatPlace === "sidebar" || chatPlace === "inline")
      ? chatPlace
      : null;
  const pageChatLeaving = useLeaving(pageChatAt, chatStill);
  // Theater, fit window, and fullscreen on a touch screen: the chat beside
  // the picture, in the room the player keeps for it (in theater only when
  // the viewer wants it beside the video).
  const asidePlace =
    playerAside != null &&
    (chatPlace === "beside-player" || !chatLayout.besidePlayer || fullscreen);
  const asideChatOpen = asidePlace && chatShown;
  const asideChatLeaving =
    useLeaving(asideChatOpen ? "aside" : null, chatStill) != null;
  // The sidebar's "Show live chat" button unfolds as the chat folds away and
  // folds as it comes back, so what is under them glides instead of jumping.
  const sidebarButtonAt = chatHidden && chatPlace === "sidebar";
  const sidebarButtonLeaving =
    useLeaving(sidebarButtonAt ? "button" : null, chatStill) != null;

  // Registered here, above the early returns: the loading and error views must
  // not unregister the dock, or the player would jump to the mini player.
  // A layout effect: the player moves in and out with the page itself, not a
  // moment later (see where PlaybackContext moves it).
  const { registerDock, setAsideOpener } = usePlaybackActions();
  const dockRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!source) return;
    registerDock(dockRef.current);
    return () => registerDock(null);
    // Do not depend on mode — re-registering on theater toggle briefly clears
    // the dock and can collapse the player into mini layout.
  }, [registerDock, source]);
  // Hidden where the chat would sit beside the picture: the player shows the
  // arrow that brings it back (fit window and fullscreen cover the page's
  // own bar). It takes the focus when Hide had it (the player clears that).
  const chatOpener = chatHidden && asidePlace;
  useEffect(() => {
    if (!chatOpener) return;
    setAsideOpener({
      label: "Show live chat",
      open: showChat,
      focus: focusArrowAfterHide,
    });
    return () => setAsideOpener(null);
  }, [chatOpener, setAsideOpener, showChat]);
  // A focus asked for and not taken as its change rendered is dropped, so it
  // never pulls the keyboard somewhere later. (The panels' buttons take it
  // in the same render; the arrow, in the player's next one.)
  useEffect(() => {
    focusAfterMove.current = false;
    focusBarAfterHide.current = false;
    if (!chatOpener) focusArrowAfterHide.current = false;
  });

  if (loading) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center">
        <LoadingIndicator label="Loading…" />
      </div>
    );
  }

  if (error || !source) {
    const backHref = channelParam
      ? `/?channel=${encodeURIComponent(channelParam)}`
      : "/";
    return (
      <div className="mx-auto max-w-lg space-y-4 py-16 text-center">
        <p className="text-gray-300">{error || "Video unavailable"}</p>
        {retry && (
          <button type="button" onClick={retry} className={button("primary")}>
            Retry
          </button>
        )}
        <div>
          <Link
            to={backHref}
            className="inline-flex items-center gap-1 text-sm text-accent hover:underline"
          >
            <ArrowIcon />
            Back
          </Link>
        </div>
      </div>
    );
  }

  const isWide = !isMobile && mode === "theater";
  // Normal view on a wide window: "More like this" has its column beside the
  // player from the start, before it is known what goes in it and also when
  // nothing does, so the player never changes size under the viewer. (A video
  // saved only to this device, a negative id, never has any.)
  const relatedRight =
    !isMobile &&
    chatLayout.wide &&
    settings.showRelatedVideos &&
    !(video && video.id < 0);
  const queueVisible = queue.length > 0;
  // Theater: "More like this" beside the comments, under the chapters, then
  // across the width (the queue, when there is one, has that column).
  const relatedBeside = isWide && !queueVisible && relatedItems.length > 0;
  const hideChat = (e: { detail: number }) => {
    const pressed = hasFocus("[data-chat-hide]");
    // Beside the picture, the arrow on it; on the page, the page's button.
    const beside =
      pressed &&
      document.activeElement?.closest("[data-horde='player-aside']") != null;
    focusBarAfterHide.current = pressed && !beside;
    focusArrowAfterHide.current = beside;
    setChatStill(fromKeyboard(e));
    updateSettings({ showChatReplay: false });
  };
  const buttons =
    source.kind === "library" ? (
      <LibraryButtons
        key={source.video.id}
        video={video ?? source.video}
        actions={actions}
        onVideoUpdated={setVideo}
        onSaveClip={openClip}
      />
    ) : (
      <StreamButtons
        key={source.url}
        source={source}
        channelParam={channelParam}
        download={streamDownload}
        onSaveClip={openClip}
      />
    );
  const sideways = chatPlace === "sideways" && (chatShown || chatHidden);
  // On the page: open where it belongs, folding away where it was. (Beside
  // the picture the chat lives in the player: the portal below.)
  // (Not in a sidebar that is going away with it: its column would hold
  // the page apart until the chat had folded, then snap shut.)
  const leavesHere = (place: "sidebar" | "inline") =>
    pageChatLeaving === place &&
    (place === "inline" || relatedRight || chatPlace === "sidebar");
  const pageChat = (place: "sidebar" | "inline") =>
    chatReady && (pageChatAt === place || leavesHere(place)) ? (
      <ChatReplayPanel
        chat={chat}
        variant={place}
        onHide={hideChat}
        move={chatMove}
        open={pageChatAt === place}
        still={chatStill}
      />
    ) : null;
  // Hidden, a small button brings it back: at the top of the sidebar where
  // the chat sits there, else in the Description row under the video.
  const showChatButton =
    chatHidden && !sideways ? (
      <ShowChatBar onShow={showChat} focus={focusBarAfterHide} />
    ) : null;
  const sidebarPanel = pageChat("sidebar");
  const sidebarButton =
    (sidebarButtonAt && showChatButton) || sidebarButtonLeaving ? (
      <Unfold open={sidebarButtonAt} still={chatStill}>
        <ShowChatBar onShow={showChat} focus={focusBarAfterHide} />
      </Unfold>
    ) : null;
  const sidebarChat =
    sidebarPanel || sidebarButton ? (
      <>
        {sidebarPanel}
        {sidebarButton}
      </>
    ) : null;
  const chatInSidebar = sidebarChat != null;
  const sidebarShown = relatedRight || chatInSidebar;
  // Theater puts the player full-bleed, so the column only holds the details
  // under it: keep it at a readable width, centred under the video.
  const contentClass = sidebarShown
    ? "mx-auto max-w-360 2xl:max-w-[116rem]"
    : isWide
      ? "mx-auto max-w-5xl xl:max-w-6xl"
      : "mx-auto max-w-5xl xl:max-w-6xl 2xl:max-w-[116rem]";

  return (
    <div
      className={`${contentClass} transition-[margin-top] duration-300 ease-fluid motion-reduce:transition-none ${isWide ? "-mt-6" : "mt-0"}`}
    >
      <div
        className={
          sidebarShown
            ? "grid gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]"
            : undefined
        }
      >
        <WatchPlayerSection
          source={source}
          isMobile={isMobile}
          isWide={isWide}
          ambientLight={isWide && settings.ambientLight}
          channelParam={channelParam}
          // A phone has them under the comments, in reach of a thumb.
          buttons={isMobile ? undefined : buttons}
          onVideoUpdated={setVideo}
          dockRef={dockRef}
          unavailable={
            video?.status === "missing" ? (
              <MissingFilePanel
                video={video}
                canDownload={can("download")}
                downloading={actions.redownloading}
                onDownloadAgain={actions.onDownloadAgain}
              />
            ) : null
          }
          sideways={
            !sideways ? undefined : chatShown ? (
              <ChatReplayPanel
                chat={chat}
                variant="sideways"
                onHide={hideChat}
              />
            ) : (
              <ShowChatBar
                onShow={showChat}
                vertical
                focus={focusBarAfterHide}
              />
            )
          }
          belowPlayer={
            clip && clipOpen ? (
              <ClipPanel
                key={clip.url}
                url={clip.url}
                title={clip.title}
                live={clip.live}
                library={video != null}
                onClose={() => setClipOpenFor(null)}
              />
            ) : null
          }
        >
          {video && (
            <EditDetails
              video={video}
              actions={actions}
              onVideoUpdated={setVideo}
            />
          )}
          <WatchInfoPanels
            source={source}
            ai={ai}
            queueVisible={queueVisible}
            sidebarShown={sidebarShown}
            columnBounded={sidebarShown || isWide}
            onVideoUpdated={setVideo}
            streamStarted={streamStarted}
            chatInline={pageChat("inline") ?? undefined}
            chatToggle={chatPlace === "sidebar" ? null : showChatButton}
            commentsRow={(comments) =>
              !comments && !relatedBeside && !isMobile ? null : (
                <TheaterRelated
                  columns={relatedBeside}
                  main={
                    <>
                      {comments}
                      {isMobile && <div className="mt-5">{buttons}</div>}
                    </>
                  }
                  cards={relatedBeside ? relatedCards(related) : []}
                  footer={relatedBeside && <RelatedMore feed={related} />}
                />
              )
            }
          />
          {!relatedRight && !relatedBeside && relatedItems.length > 0 && (
            <RelatedGrid feed={related} />
          )}
        </WatchPlayerSection>

        {sidebarShown && (
          <WatchSidebar
            chat={sidebarChat ?? undefined}
            related={relatedRight ? relatedItems : null}
            feed={related}
            hasQueue={queueVisible}
          />
        )}
      </div>

      {playerAside &&
        chatReady &&
        (asideChatOpen || asideChatLeaving) &&
        createPortal(
          <ChatReplayPanel
            chat={chat}
            variant="beside-player"
            onHide={hideChat}
            move={chatMove}
            open={asideChatOpen}
            still={chatStill}
          />,
          playerAside
        )}
    </div>
  );
}
