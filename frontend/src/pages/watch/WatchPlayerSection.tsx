import { useEffect, type ReactNode, type RefObject } from "react";
import type { Video } from "../../types";
import AmbientLight from "./AmbientLight";
import SourceChangeBanners from "./SourceChangeBanners";
import WatchHeader from "./WatchHeader";
import type { StreamDownload } from "./useStreamDownload";
import type { WatchSource } from "./useWatchVideo";

/**
 * The player dock (the page registers it, see PlaybackContext) and the title block under it. The rest of the page goes in
 * `children`, inside the same padded column.
 */
export default function WatchPlayerSection({
  source,
  isMobile,
  isWide,
  ambientLight,
  channelParam,
  streamDownload,
  onVideoUpdated,
  dockRef,
  belowPlayer,
  unavailable,
  sideways,
  children,
}: {
  source: WatchSource;
  isMobile: boolean;
  isWide: boolean;
  /** Light the page around the player from the picture (theater). */
  ambientLight: boolean;
  channelParam: string;
  streamDownload: StreamDownload;
  onVideoUpdated: (video: Video) => void;
  /** The element the player is reparented into; registered by the page. */
  dockRef: RefObject<HTMLDivElement | null>;
  /** Shown right under the player, above the title (the clip picker). */
  belowPlayer?: ReactNode;
  /** Shown where the player would be when there is nothing to play. */
  unavailable?: ReactNode;
  /**
   * A phone turned sideways on a past stream: the player and this (the live
   * chat, or the button that brings it back) fill the screen side by side.
   */
  sideways?: ReactNode;
  children: ReactNode;
}) {
  const isSideways = sideways != null;
  // Nothing behind the full-screen layout scrolls, and the nav bars step aside.
  useEffect(() => {
    if (!isSideways) return;
    // A class, not inline styles: dialogs save and restore inline overflow,
    // and restoring out of order would leave the page stuck unscrollable.
    document.body.classList.add("watch-sideways");
    window.scrollTo(0, 0);
    return () => document.body.classList.remove("watch-sideways");
  }, [isSideways]);

  const playerOuterClass = isMobile
    ? "relative left-1/2 w-screen -translate-x-1/2 bg-black"
    : `relative left-1/2 -translate-x-1/2 bg-black transition-[width] duration-300 ease-fluid motion-reduce:transition-none ${
        // Full bleed, minus the chat when it is docked at the side.
        isWide ? "w-[calc(100vw-var(--horde-chat-dock,0px))]" : "w-full"
      }`;
  const playerInnerClass = isWide && !isMobile ? "mx-auto w-full" : "w-full";
  const playerMetaClass =
    "transition-[padding] duration-300 ease-fluid motion-reduce:transition-none" +
    (isWide ? " px-3 md:px-6" : "");

  return (
    <div className="min-w-0">
      {/* The same elements in both layouts: the dock must not remount, or
          the player would lose its host. The light is placed against this
          box, which is no stacking context, so it stays under the page's
          text and panels. */}
      <div className="relative">
        {ambientLight && <AmbientLight dockRef={dockRef} />}
        <div
          className={
            isSideways
              ? "fixed inset-0 z-40 flex bg-black pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]"
              : playerOuterClass
          }
          data-horde={isSideways ? "watch-sideways" : undefined}
          // What a card opening this video morphs into (components/watchMorph).
          data-watch-player={
            source.kind === "library" ? String(source.video.id) : source.url
          }
        >
          <div
            className={
              isSideways ? "flex min-w-0 flex-1 items-center" : playerInnerClass
            }
          >
            <div ref={dockRef} className="w-full" />
            {unavailable}
          </div>
          {isSideways && (
            <div className="flex h-full shrink-0 py-2 pr-2">{sideways}</div>
          )}
        </div>
      </div>

      <div className={playerMetaClass}>
        {belowPlayer}
        {source.kind === "library" && (
          <SourceChangeBanners
            video={source.video}
            onVideoUpdated={onVideoUpdated}
          />
        )}
        <WatchHeader
          source={source}
          channelParam={channelParam}
          streamDownload={streamDownload}
        />
        {children}
      </div>
    </div>
  );
}
