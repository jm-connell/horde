import { memo } from "react";
import VideoCard from "../../components/VideoCard";
import { videoGridClassName } from "./videoGridClassName";
import type { Video } from "../../types";
import { videoProgress } from "./videoProgress";

/** What every grid of library cards on the page shares. */
export interface LibraryGridOptions {
  sidebarCollapsed: boolean;
  showViewCount: boolean;
  showProgress: boolean;
  selectMode: boolean;
  selectedIds: ReadonlySet<number>;
  onToggle: (id: number, index: number, shift: boolean) => void;
}

/**
 * The cards of a list of library videos. Every card is in the DOM: the library
 * is a normal page-scrolling list so keyboard Tab order, find-in-page and
 * screen-reader navigation reach all of it. Drawing them again is slow in a
 * large library: keep the props the same while nothing in the grid changes.
 */
export default memo(function LibraryGrid({
  videos,
  indexOffset = 0,
  searchQuery,
  options,
}: {
  videos: Video[];
  /** Position of the first card among all selectable cards on the page. */
  indexOffset?: number;
  searchQuery: string;
  options: LibraryGridOptions;
}) {
  return (
    <div className={videoGridClassName(options.sidebarCollapsed)}>
      {videos.map((v, idx) => (
        <VideoCard
          key={v.id}
          video={v}
          layout="feed"
          searchQuery={searchQuery}
          showViewCount={options.showViewCount}
          progress={options.showProgress ? videoProgress(v) : undefined}
          selectable={options.selectMode}
          selected={options.selectedIds.has(v.id)}
          onSelect={(id, e) =>
            options.onToggle(id, indexOffset + idx, e.shiftKey)
          }
        />
      ))}
    </div>
  );
});
