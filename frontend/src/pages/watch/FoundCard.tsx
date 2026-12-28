import { Link } from "react-router-dom";
import CardCopy from "../../components/CardCopy";
import FadeImage from "../../components/FadeImage";
import QueueButton from "../../components/QueueButton";
import ThumbPlaceholder from "../../components/ThumbPlaceholder";
import { useStreamWarmup } from "../../hooks/useStreamWarmup";
import { formatDuration } from "../../utils";
import type { RelatedItem } from "./relatedItems";

/** A related broadcast: its thumbnail has no LIVE badge. */
export function LiveNowLabel() {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-semibold leading-none text-danger">
      <span
        aria-hidden
        className="h-2 w-2 animate-pulse rounded-full bg-red-500 motion-reduce:animate-none"
      />
      Live now
    </span>
  );
}

export function DownloadedBadge() {
  return (
    <span className="shrink-0 text-xs font-medium leading-none text-success">
      Downloaded
    </span>
  );
}

/** The picture, with how long the video is in its corner. */
export function RelatedThumb({ item: v }: { item: RelatedItem }) {
  return (
    <>
      {v.thumb ? (
        <FadeImage
          decoding="async"
          width={320}
          height={180}
          src={v.thumb}
          alt=""
          loading="lazy"
          className="h-full w-full object-cover"
          fallback={<ThumbPlaceholder />}
        />
      ) : (
        <ThumbPlaceholder />
      )}
      {v.durationSec != null && !v.live && (
        <span className="pointer-events-none absolute bottom-2 right-2 z-10 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white">
          {formatDuration(v.durationSec)}
        </span>
      )}
    </>
  );
}

/** One "More like this" card for a video that may not be downloaded. */
export function FoundCard({ item: v }: { item: RelatedItem }) {
  const warmup = useStreamWarmup();
  return (
    <Link
      to={v.href}
      {...warmup(v.href)}
      data-horde="related-item"
      className="ui-card ui-card-enter group flex h-full min-w-0 flex-col overflow-hidden rounded-xl bg-ink-900 ring-1 ring-ink-700 transition-colors hover:ring-accent/60"
    >
      <div className="relative aspect-video w-full overflow-hidden bg-ink-800/60">
        <RelatedThumb item={v} />
        {v.queueEntry && <QueueButton entry={v.queueEntry} />}
      </div>
      <CardCopy
        title={v.title}
        channel={v.channel}
        facts={v.facts}
        action={
          v.live || v.downloaded ? (
            <span className="flex items-center gap-2">
              {v.live && <LiveNowLabel />}
              {v.downloaded && <DownloadedBadge />}
            </span>
          ) : null
        }
      />
    </Link>
  );
}
