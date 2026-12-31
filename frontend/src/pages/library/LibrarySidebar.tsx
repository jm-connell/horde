import type { ReactNode, Ref } from "react";
import ChannelSidebar from "../../components/ChannelSidebar";
import type { ChannelStat } from "../../types";
import { useBackToClose } from "../../hooks/useBackToClose";
import type { Settings } from "../../hooks/useSettings";
import { ChevronIcon } from "../../components/icons";

type SidebarProps = React.ComponentProps<typeof ChannelSidebar>;

/** The arrow that opens the folded channel list: first in the page's header. */
export function SidebarExpandButton({
  buttonRef,
  hidden,
  onClick,
}: {
  buttonRef: Ref<HTMLButtonElement>;
  /** The overlay is open, and has the arrow. */
  hidden: boolean;
  onClick: () => void;
}) {
  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={onClick}
      title="Expand channels"
      aria-label="Expand channels"
      className={`ui-panel ui-interactive flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-base text-muted ring-1 ring-ink-700 hover:bg-ink-800 hover:text-accent max-md:hidden ${
        hidden ? "invisible" : ""
      }`}
    >
      <ChevronIcon className="-rotate-90" />
    </button>
  );
}

/** The channel rail beside the library, and its overlay on narrow screens. */
export default function LibrarySidebar({
  channels,
  activeChannel,
  channelSort,
  sidebarCollapsed,
  narrowViewport,
  overlayOpen,
  overlayVisible,
  showAllChannels,
  onToggleShowAll,
  onSelectChannel,
  onSelectRemoteChannel,
  collapseRef,
  onClose,
}: {
  channels: ChannelStat[];
  activeChannel: string | null;
  channelSort: Settings["channelSort"];
  sidebarCollapsed: boolean;
  narrowViewport: boolean;
  overlayOpen: boolean;
  overlayVisible: boolean;
  showAllChannels: boolean;
  onToggleShowAll: () => void;
  onSelectChannel: SidebarProps["onSelectChannel"];
  onSelectRemoteChannel: SidebarProps["onSelectRemoteChannel"];
  collapseRef: Ref<HTMLButtonElement>;
  onClose: () => void;
}) {
  useBackToClose(narrowViewport && overlayOpen, onClose);
  const sidebar = (
    <ChannelSidebar
      channels={channels}
      activeChannel={activeChannel}
      channelSort={channelSort}
      showAllChannels={showAllChannels}
      onSelectChannel={onSelectChannel}
      onSelectRemoteChannel={onSelectRemoteChannel}
      onToggleShowAll={onToggleShowAll}
    />
  );
  // The arrow sits where the header's was (within a few pixels), so the list
  // can be opened and closed without moving the mouse.
  const heading: ReactNode = (
    <div className="mb-2 flex shrink-0 items-center gap-1">
      <button
        ref={collapseRef}
        type="button"
        onClick={onClose}
        title="Collapse sidebar"
        aria-label="Collapse sidebar"
        className="ui-interactive flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-base text-muted hover:bg-ink-800 hover:text-accent"
      >
        <ChevronIcon className="rotate-90" />
      </button>
      <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
        Channels
      </h2>
    </div>
  );
  const railOpen = !narrowViewport && !sidebarCollapsed;
  return (
    <>
      {/* Narrow: the list over the page, from the page's left edge. */}
      {narrowViewport && overlayVisible && (
        <div className="fixed inset-0 z-50 hidden md:block">
          <button
            type="button"
            aria-label="Close channels"
            className={`absolute inset-0 bg-ink-950/60 backdrop-blur-xs transition-opacity duration-300 ease-fluid ${
              overlayOpen ? "opacity-100" : "opacity-0"
            }`}
            onClick={onClose}
          />
          <div
            className={`absolute left-6 top-0 flex h-full max-w-[85vw] flex-col pb-3 pt-20 transition-transform duration-300 ease-fluid ${
              // Clear left-6 so the panel fully exits the viewport.
              overlayOpen ? "translate-x-0" : "-translate-x-[calc(100%+1.5rem)]"
            }`}
          >
            <div className="ui-panel ui-panel-legible flex max-h-full w-56 flex-col overflow-hidden rounded-xl bg-ink-900 p-2 ring-1 ring-ink-700">
              {heading}
              <div className="min-h-0 overflow-y-auto">{sidebar}</div>
            </div>
          </div>
        </div>
      )}

      {/* Folded it takes no room, and gives back the row's gap (gap-6). */}
      <aside
        data-horde="sidebar"
        className={`relative hidden shrink-0 transition-[width,margin] duration-300 ease-fluid motion-reduce:transition-none md:block ${
          railOpen ? "w-56" : "-mr-6 w-0"
        }`}
      >
        {railOpen && (
          // Fades in late (ease-in), once the page has slid out from over it.
          <div className="ui-panel sticky top-20 h-fit w-56 rounded-xl bg-ink-900 p-2 ring-1 ring-ink-700 transition-opacity duration-200 ease-in starting:opacity-0">
            {heading}
            {sidebar}
          </div>
        )}
      </aside>
    </>
  );
}
