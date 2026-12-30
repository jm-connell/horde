import { Link } from "react-router-dom";
import ChannelFeedCard from "../../components/ChannelFeedCard";
import VideoCard from "../../components/VideoCard";
import type { AskSearchHit } from "../../types";
import { formatTimestamp } from "../../utils";
import { askWatchPath } from "../ask/askLinks";
import type { LibraryGridOptions } from "./LibraryGrid";
import { videoProgress } from "./videoProgress";
import type { MixedItem } from "./mixResults";
import { Snippet } from "./SaidInVideos";
import SearchPlaceholderCard from "./SearchPlaceholderCard";
import type { useGlobalSearch } from "./useGlobalSearch";
import { videoGridClassName } from "./videoGridClassName";

/** Cards shown while the library, catalogs and captions are searched. */
const LOADING_CARDS = 8;

/** Lines a card keeps free for its moment: two of text, and the gap above. */
const MOMENT_LINES = 2;

/**
 * Where the video says the words: a link to that moment, on the last lines of
 * its card. One for each card, and never more than two lines, so that the cards
 * beside it can fill theirs (see cardCopyPlan). It lies over the card, since the
 * card is a link itself.
 */
function Moment({
  moments,
  libraryVideoId,
}: {
  moments: AskSearchHit[];
  libraryVideoId: number | null;
}) {
  const hit = moments.find((m) => !m.in_description) ?? moments[0];
  if (!hit) return null;
  return (
    <p className="ui-card-foot pointer-events-none absolute transition-transform duration-200 ease-fluid motion-reduce:transition-none inset-x-3 bottom-3 line-clamp-2 text-xs leading-4 text-gray-400">
      <Link
        to={askWatchPath({
          ...hit,
          library_video_id: libraryVideoId ?? hit.library_video_id,
        })}
        className="pointer-events-auto mr-1.5 font-mono text-accent hover:underline"
      >
        {hit.in_description ? "Description" : formatTimestamp(hit.start_sec)}
      </Link>
      <Snippet text={hit.snippet} />
    </p>
  );
}

/**
 * Every source's results in one grid, best first. Library cards can be
 * selected like the library's own; others can be streamed or downloaded.
 */
export default function MixedResults({
  items,
  loading,
  query,
  grid,
  global,
  selectIndex,
  onChannelClick,
}: {
  items: MixedItem[];
  /** The library, catalogs and captions are still being searched. */
  loading: boolean;
  query: string;
  grid: LibraryGridOptions;
  global: ReturnType<typeof useGlobalSearch>;
  /** Each library video's place among the page's selectable cards. */
  selectIndex: ReadonlyMap<number, number>;
  onChannelClick: (hit: { name: string; url: string | null }) => void;
}) {
  if (loading) {
    return (
      <div className={videoGridClassName(grid.sidebarCollapsed)}>
        {Array.from({ length: LOADING_CARDS }, (_, i) => (
          <SearchPlaceholderCard key={i} label="Searching…" />
        ))}
      </div>
    );
  }
  if (!items.length) {
    return (
      <p className="py-2 text-sm text-muted" role="status">
        Nothing matches.
      </p>
    );
  }
  return (
    <div className={videoGridClassName(grid.sidebarCollapsed)}>
      {items.map((item) => (
        <div
          key={item.key}
          data-horde="mixed-item"
          data-key={item.key}
          className="ui-card-hover-area group relative"
        >
          {item.kind === "slot" ? (
            <SearchPlaceholderCard />
          ) : item.kind === "library" ? (
            <>
              <VideoCard
                video={item.video}
                layout="feed"
                searchQuery={query}
                showViewCount={grid.showViewCount}
                progress={
                  grid.showProgress ? videoProgress(item.video) : undefined
                }
                selectable={grid.selectMode}
                selected={grid.selectedIds.has(item.video.id)}
                onSelect={(id, e) =>
                  grid.onToggle(id, selectIndex.get(id) ?? 0, e.shiftKey)
                }
                foot={item.moments.length ? MOMENT_LINES : 0}
              />
              <Moment moments={item.moments} libraryVideoId={item.video.id} />
            </>
          ) : (
            <>
              <ChannelFeedCard
                entry={item.entry}
                channelName={item.entry.channel || "Unknown channel"}
                layout="grid"
                inLibrary={false}
                searchQuery={query}
                onDownload={() => global.queueRemoteDownload(item.entry)}
                downloading={global.streamDownloading.has(item.entry.url)}
                skipRemotePreview
                onChannelClick={onChannelClick}
                foot={item.moments.length ? MOMENT_LINES : 0}
              />
              <Moment moments={item.moments} libraryVideoId={null} />
            </>
          )}
        </div>
      ))}
    </div>
  );
}
