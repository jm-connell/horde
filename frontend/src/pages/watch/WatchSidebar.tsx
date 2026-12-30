import { Fragment, type ReactNode } from "react";
import { Link } from "react-router-dom";
import LoadingIndicator from "../../components/LoadingIndicator";
import PlaybackQueue from "../../components/PlaybackQueue";
import QueueButton from "../../components/QueueButton";
import { useStreamWarmup } from "../../hooks/useStreamWarmup";
import { DownloadedBadge, LiveNowLabel, RelatedThumb } from "./FoundCard";
import { relatedCards } from "./relatedCards";
import type { RelatedItem } from "./relatedItems";
import type { RelatedFeed } from "./useRelatedFeed";
import { button } from "../../components/buttons";

const channelHref = (name: string) => `/?channel=${encodeURIComponent(name)}`;

/**
 * The right-hand column beside the player: a past stream's live chat, the
 * playback queue and "More like this".
 */
export function WatchSidebar({
  related,
  feed,
  hasQueue,
  chat,
}: {
  /** "More like this", perhaps still empty; null leaves it out. */
  related: RelatedItem[] | null;
  feed: RelatedFeed;
  hasQueue: boolean;
  /** Live chat (or the bar that brings it back), first in the column. */
  chat?: ReactNode;
}) {
  const warmup = useStreamWarmup();
  return (
    <aside className="hidden space-y-6 xl:block">
      {chat}
      {hasQueue && <PlaybackQueue className="sticky top-20" />}
      {related && (
        <div className={hasQueue || chat ? "" : "sticky top-20"}>
          <div className="space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">
              More like this
            </h3>
            <div className="space-y-2">
              {/* The title link stretches over the whole row; the channel name
                and queue button sit above it as their own targets. Every row
                is as tall as its 16:9 thumbnail, or as the text at a large
                Text size: two lines of title, the channel, then posted, views
                and marks on one line. So rows match and thumbnails are never
                stretched. */}
              {related.map((v) => (
                <div
                  key={v.key}
                  {...warmup(v.href)}
                  data-horde="related-item"
                  className="group relative flex items-start gap-2 rounded-lg p-1 transition-colors hover:bg-ink-800"
                >
                  <div className="relative aspect-video w-40 shrink-0 overflow-hidden rounded-lg bg-ink-800">
                    <RelatedThumb item={v} />
                    {v.queueEntry && (
                      <QueueButton
                        entry={v.queueEntry}
                        className="right-1 top-1 px-1.5 py-0.5 text-[11px]"
                      />
                    )}
                  </div>
                  <div className="h-[max(5.625rem,0.5rem+4.5rem*var(--ui-text-scale,1))] min-w-0 flex-1 overflow-hidden py-0.5">
                    <Link
                      to={v.href}
                      className="line-clamp-2 text-sm font-medium text-gray-200 after:absolute after:inset-0 after:rounded-lg group-hover:text-accent"
                    >
                      {v.title}
                    </Link>
                    {v.channel && (
                      <Link
                        to={channelHref(v.channel)}
                        className="relative z-10 mt-0.5 block truncate text-xs text-muted hover:text-accent hover:underline"
                      >
                        {v.channel}
                      </Link>
                    )}
                    {(v.facts.length > 0 || v.live || v.downloaded) && (
                      <p className="mt-0.5 flex items-center gap-2 text-xs text-muted">
                        {v.facts.length > 0 && (
                          <span className="min-w-0 truncate">
                            {v.facts.map((fact, i) => (
                              <Fragment key={fact.text}>
                                {i > 0 && <span aria-hidden> · </span>}
                                <span title={fact.title}>{fact.text}</span>
                              </Fragment>
                            ))}
                          </span>
                        )}
                        {v.live && <LiveNowLabel />}
                        {v.downloaded && <DownloadedBadge />}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
            {related.length > 0 || feed.failed ? (
              <RelatedMore feed={feed} />
            ) : feed.loading ? (
              <LoadingIndicator label="Loading more like this" className="" />
            ) : (
              <p className="text-xs text-muted">
                Nothing yet. Other videos in the library will show up here.
              </p>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}

/** The end of a list that goes on: watched for, and what became of the next page. */
export function RelatedMore({ feed }: { feed: RelatedFeed }) {
  return (
    <>
      <div ref={feed.sentinelRef} className="h-4" />
      {feed.loadingMore && <LoadingIndicator label="Loading more" />}
      {feed.failed && (
        <p className="flex items-center gap-3 text-xs text-muted">
          Could not load more videos.
          <button
            type="button"
            onClick={feed.loadMore}
            className={button("secondary", "xs")}
          >
            Try again
          </button>
        </p>
      )}
    </>
  );
}

/** "More like this" as a card grid under the video, when there is no sidebar. */
export function RelatedGrid({ feed }: { feed: RelatedFeed }) {
  return (
    <div className="mt-6">
      <h3 className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-400">
        More like this
      </h3>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
        {relatedCards(feed)}
      </div>
      <RelatedMore feed={feed} />
    </div>
  );
}
