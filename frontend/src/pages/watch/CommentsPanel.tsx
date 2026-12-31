import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../../api";
import { button } from "../../components/buttons";
import Collapse from "../../components/Collapse";
import { ChevronIcon, HeartIcon, RefreshIcon } from "../../components/icons";
import LinkifiedText from "../../components/LinkifiedText";
import LoadingIndicator from "../../components/LoadingIndicator";
import OverlayScrollThumb from "../../components/OverlayScrollThumb";
import { useAuth } from "../../context/AuthContext";
import { useSettings } from "../../hooks/useSettings";
import {
  useLiveCommentSteps,
  useRefreshVideoComments,
  useVideoComments,
} from "../../queries/comments";
import type { CommentItem, VideoComments } from "../../types";
import {
  formatCompactCount,
  formatDate,
  formatRelative,
  safeHref,
} from "../../utils";

/** Threads shown at first, and how many more each scroll to the end adds. */
const PAGE = 20;
/** The first read from YouTube when nothing is saved (top comments). */
const FIRST_LIVE_LIMIT = 100;
/** Longer comments start clamped to a few lines. */
const LONG_CHARS = 500;
const LONG_LINES = 8;

/** Back up to the player a comment's timestamp just seeked. */
function scrollToPlayer() {
  window.scrollTo({
    top: 0,
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth",
  });
}

function youtubeUrl(youtubeId: string, commentId?: string): string {
  const base = `https://www.youtube.com/watch?v=${encodeURIComponent(youtubeId)}`;
  return commentId ? `${base}&lc=${encodeURIComponent(commentId)}` : base;
}

const UNAVAILABLE_NOTE =
  "YouTube does not show this video's comments (it may be private, removed, members-only or age-restricted).";
const NONE_NOTE = "No comments yet.";

/** Why the panel has no (or only older) comments, from the saved status. */
function savedNote(data: VideoComments, empty: boolean): string | null {
  const saved = data.fetched_at ? formatDate(data.fetched_at) : "";
  switch (data.status) {
    case "pending":
      return empty
        ? "Horde saves the top comments in the background; they will show up here soon."
        : null;
    case "failed":
      return empty ? "Horde could not fetch the comments from YouTube." : null;
    case "disabled":
      return empty
        ? "Comments are turned off for this video."
        : `Comments are turned off on YouTube now; these were saved ${saved}.`;
    case "unavailable":
      return empty
        ? UNAVAILABLE_NOTE
        : `YouTube no longer shows this video's comments; these were saved ${saved}.`;
    default:
      return empty ? NONE_NOTE : null;
  }
}

function liveError(error: unknown): string {
  if (error instanceof ApiError && error.code === "youtube_rate_limited") {
    return "YouTube is limiting requests right now; try again later.";
  }
  if (error instanceof ApiError && error.code === "youtube_unreachable") {
    return "Could not reach YouTube; try again later.";
  }
  return "Could not load comments from YouTube.";
}

function Comment({
  comment,
  youtubeId,
  reply = false,
}: {
  comment: CommentItem;
  youtubeId: string;
  reply?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [showReplies, setShowReplies] = useState(false);
  const repliesId = useId();
  const linked = !useAuth().user?.hide_youtube_links;
  const long =
    comment.text.length > LONG_CHARS ||
    comment.text.split("\n").length > LONG_LINES;
  const replies = comment.replies ?? [];
  const likes = comment.like_count ?? 0;

  return (
    <li data-comment-id={comment.id}>
      <div className="flex flex-wrap items-baseline gap-x-2 text-xs">
        <span
          className={
            comment.author_is_uploader
              ? "rounded-md bg-ink-800 px-1.5 py-0.5 font-medium text-accent"
              : "font-medium text-gray-200"
          }
        >
          {comment.author || "Unknown"}
        </span>
        {comment.is_pinned && <span className="text-muted">Pinned</span>}
        {comment.published_at && !linked && (
          <span className="text-muted">
            {formatRelative(comment.published_at)}
          </span>
        )}
        {comment.published_at && linked && (
          <a
            href={safeHref(youtubeUrl(youtubeId, comment.id))}
            target="_blank"
            rel="noreferrer"
            className="text-muted hover:text-accent"
            title="Open this comment on YouTube"
          >
            {formatRelative(comment.published_at)}
          </a>
        )}
      </div>
      <p
        className={`mt-1 whitespace-pre-wrap break-words text-sm text-gray-300 ${
          long && !expanded ? "line-clamp-6" : ""
        }`}
      >
        <LinkifiedText text={comment.text} onTimestamp={scrollToPlayer} />
      </p>
      {(long || likes > 0 || comment.is_hearted || replies.length > 0) && (
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
          {long && (
            <button
              type="button"
              className="ui-interactive text-accent hover:underline"
              onClick={() => setExpanded((v) => !v)}
            >
              {expanded ? "Show less" : "Read more"}
            </button>
          )}
          {likes > 0 && (
            <span>
              {formatCompactCount(likes)} {likes === 1 ? "like" : "likes"}
            </span>
          )}
          {comment.is_hearted && (
            <span className="inline-flex items-center gap-1 text-accent">
              <HeartIcon /> by the creator
            </span>
          )}
          {!reply && replies.length > 0 && (
            <button
              type="button"
              className="ui-interactive font-medium text-accent hover:underline"
              aria-expanded={showReplies}
              aria-controls={repliesId}
              onClick={() => setShowReplies((v) => !v)}
            >
              {showReplies
                ? "Hide replies"
                : `${replies.length} ${replies.length === 1 ? "reply" : "replies"}`}
            </button>
          )}
        </div>
      )}
      {!reply && showReplies && (
        <ol
          id={repliesId}
          className="mt-3 ml-1 space-y-3 border-l border-ink-700 pl-3"
        >
          {replies.map((r) => (
            <Comment key={r.id} comment={r} youtubeId={youtubeId} reply />
          ))}
        </ol>
      )}
    </li>
  );
}

/**
 * Comments under the video, in a box that scrolls on its own: the ones saved
 * with a library video, then more read from YouTube as the box nears its end
 * (past the saved ones). A streamed video has none saved, so its top comments
 * load from YouTube right away. The heading folds the box away (kept, like the
 * description's); comments that are off, or none at all, start folded.
 */
export default function CommentsPanel({
  videoId,
  streamYoutubeId,
  readNow = true,
}: {
  /** A library video: its saved comments. */
  videoId: number | null;
  /** A streamed YouTube video (when `videoId` is null). */
  streamYoutubeId: string | null;
  /** Whether comments may be read from YouTube yet (a stream waits to start). */
  readNow?: boolean;
}) {
  const headingId = useId();
  const bodyId = useId();
  const [settings, updateSettings] = useSettings();
  // Opened by hand while there is nothing to show (see `nothing` below).
  const [openedEmpty, setOpenedEmpty] = useState(false);
  const saved = useVideoComments(videoId);
  const youtubeId =
    videoId !== null ? (saved.data?.youtube_id ?? null) : streamYoutubeId;
  // With nothing saved to show (a streamed video, or a library video whose
  // comments are not saved yet), the top comments are read from YouTube at once.
  const autoLive =
    youtubeId !== null &&
    (videoId === null ||
      (saved.data !== undefined &&
        (saved.data.items ?? []).length === 0 &&
        (saved.data.status === "pending" || saved.data.status === "failed")));
  // The steps read from YouTube so far (e.g. [300, 1000]); the last is current.
  const [asked, setLimits] = useState<number[]>([]);
  const limits = asked.length === 0 && autoLive ? [FIRST_LIVE_LIMIT] : asked;
  const liveSteps = useLiveCommentSteps(readNow ? youtubeId : null, limits);
  const current = liveSteps[liveSteps.length - 1] ?? null;
  const [shown, setShown] = useState(PAGE);
  const { can } = useAuth();
  const refresh = useRefreshVideoComments(videoId);
  const threadsRef = useRef<HTMLDivElement>(null);

  // Shown once the server says the video has comments to show (not for a file
  // that never came from YouTube), so the panel never flashes in and out.
  if (
    videoId !== null &&
    (saved.isPending ||
      saved.data?.status === "not_youtube" ||
      saved.data?.status === "off")
  )
    return null;
  if (videoId === null && !streamYoutubeId) return null;

  const okSteps = liveSteps.flatMap((q) =>
    q.data?.status === "ok" ? [q.data] : []
  );
  const latestOk = okSteps[okSteps.length - 1] ?? null;
  // Only the first step reads replies; later, longer lists keep them.
  const replies = new Map<string, CommentItem[]>();
  for (const step of okSteps) {
    for (const c of step.items ?? []) {
      if (c.replies?.length) replies.set(c.id, c.replies);
    }
  }
  const savedItems = saved.data?.items ?? [];
  const seen = new Set(savedItems.map((c) => c.id));
  const items = [
    ...savedItems,
    ...(latestOk?.items ?? [])
      .filter((c) => !seen.has(c.id))
      .map((c) =>
        c.replies?.length ? c : { ...c, replies: replies.get(c.id) ?? [] }
      ),
  ];
  const nextLimit =
    current === null
      ? (saved.data?.next_limit ?? null)
      : current.data?.status === "ok"
        ? (current.data.next_limit ?? null)
        : null;
  const total = latestOk?.total_count ?? saved.data?.total_count ?? null;
  const loadingLive = current?.isFetching ?? false;
  const liveFailed = !loadingLive && current?.isError === true;

  let note: string | null = null;
  const refused = liveSteps.find((q) => q.data && q.data.status !== "ok")?.data;
  if (refused && items.length === 0) {
    note =
      refused.status === "disabled"
        ? "Comments are turned off for this video."
        : UNAVAILABLE_NOTE;
  } else if (saved.data && latestOk === null && !loadingLive) {
    note = savedNote(saved.data, items.length === 0);
  } else if (latestOk && items.length === 0 && !loadingLive) {
    note = NONE_NOTE;
  }
  // Nothing to show, yet or at all (still loading, off or hidden on YouTube,
  // none): the box stays folded, so it never opens on a spinner only to fold
  // again, and opening it says why it is empty. A failure is worth showing,
  // so it follows the preference like a list of comments does.
  const failed =
    saved.isError ||
    refresh.isError ||
    liveFailed ||
    (saved.data?.status === "failed" && latestOk === null && !loadingLive);
  const nothing = items.length === 0 && !failed;
  const expanded = nothing ? openedEmpty : settings.commentsExpanded;
  const toggle = () => {
    if (nothing) setOpenedEmpty((v) => !v);
    else updateSettings({ commentsExpanded: !expanded });
  };
  // Fetching and saving again (Edit details): the saved list replaces what a
  // live read showed, so scrolling for more starts again from the saved ones.
  const canRefresh =
    videoId !== null && youtubeId !== null && can("edit_metadata");
  const refreshNow = () =>
    refresh.mutate(undefined, { onSuccess: () => setLimits([]) });
  const savedAt = saved.data?.fetched_at ?? null;
  // Scrolling to the end shows more of the list, then reads more from YouTube.
  const canShowMore = shown < items.length;
  const canReadMore = items.length > 0 && nextLimit !== null;
  const more = () => {
    if (canShowMore) {
      setShown((n) => n + PAGE);
    } else if (canReadMore) {
      setLimits([...limits, nextLimit]);
      setShown((n) => n + PAGE);
    }
  };

  return (
    <section aria-labelledby={headingId} data-horde="comments">
      {/* The heading row of the summary and the description, over the box. */}
      <div className="flex items-center justify-between gap-3 py-2">
        <h2 id={headingId} className="min-w-0 flex-1">
          <button
            type="button"
            onClick={toggle}
            aria-expanded={expanded}
            aria-controls={bodyId}
            className="ui-panel-toggle ui-interactive flex w-full items-center text-left text-xs font-semibold uppercase tracking-wide text-gray-400 hover:text-accent"
          >
            <span className="ui-panel-toggle-press inline-flex items-center gap-2 transition-transform">
              <span>
                Comments
                {total !== null && total > 0 && (
                  <>
                    {" "}
                    <span className="font-normal text-muted">
                      {formatCompactCount(total)}
                    </span>
                  </>
                )}
              </span>
              <ChevronIcon
                className={`transition-transform duration-200 ease-fluid ${expanded ? "rotate-180" : ""}`}
              />
            </span>
          </button>
        </h2>
        <div className="flex items-center gap-3">
          {canRefresh && (
            <button
              type="button"
              className="ui-interactive inline-flex items-center text-xs text-muted hover:text-accent disabled:opacity-50"
              aria-label="Refresh comments"
              title={
                savedAt
                  ? `Refresh comments (saved ${formatRelative(savedAt)})`
                  : "Refresh comments"
              }
              disabled={refresh.isPending}
              onClick={refreshNow}
            >
              <RefreshIcon
                className={refresh.isPending ? "motion-safe:animate-spin" : ""}
              />
            </button>
          )}
        </div>
      </div>

      <Collapse open={expanded}>
        <div
          id={bodyId}
          data-horde="comments-box"
          className="ui-panel space-y-3 rounded-xl border border-ink-700 bg-ink-900 px-4 py-3 ring-1 ring-ink-700"
        >
          {saved.isError && (
            <p className="text-sm text-muted">Could not load the comments.</p>
          )}
          {note && <p className="text-sm text-muted">{note}</p>}

          {items.length > 0 && youtubeId && (
            // The same overlay thumb as the description and chapters.
            // It reaches into the box's padding, so the thumb is at its edge.
            <div className="group relative -mr-4">
              <div
                ref={threadsRef}
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be keyboard-focusable (axe scrollable-region-focusable)
                tabIndex={0}
                aria-label="Comment threads"
                data-horde="comment-threads-scroll"
                // Theater sets the variable to end the comments level with
                // the cards beside them (`TheaterRelated`).
                className="horde-meta-scrollbar max-h-[var(--horde-comments-fit,min(36rem,70vh))] overflow-y-auto rounded-md pr-7 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                <ol data-horde="comment-threads" className="space-y-4">
                  {items.slice(0, shown).map((c) => (
                    <Comment key={c.id} comment={c} youtubeId={youtubeId} />
                  ))}
                </ol>
                {expanded &&
                  (canShowMore || canReadMore) &&
                  !loadingLive &&
                  !liveFailed &&
                  !refresh.isPending && (
                    <MoreOnScroll
                      onMore={more}
                      armKey={`${shown}:${items.length}:${limits.length}`}
                    />
                  )}
                {loadingLive && (
                  <LoadingIndicator
                    label="Loading more comments"
                    className="py-3"
                  />
                )}
              </div>
              <OverlayScrollThumb
                scrollRef={threadsRef}
                revision={`${expanded}-${shown}-${items.length}`}
              />
            </div>
          )}

          {refresh.isError && (
            <p className="text-sm text-warning" role="status">
              {liveError(refresh.error)}
            </p>
          )}
          {liveFailed && current && (
            <p className="text-sm text-warning" role="status">
              {liveError(current.error)}
            </p>
          )}
          {(loadingLive || refresh.isPending) && items.length === 0 && (
            <LoadingIndicator className="py-3" />
          )}

          {liveFailed && current && items.length > 0 && (
            <div>
              <button
                type="button"
                className={button("secondary", "xs")}
                onClick={() => void current.refetch()}
              >
                Try again
              </button>
            </div>
          )}
        </div>
      </Collapse>
    </section>
  );
}

/**
 * Calls `onMore` when the end of the list scrolls into view of the box it
 * scrolls in (or is in view already). `armKey` changes after each step, so a
 * list still too short to fill the box keeps loading.
 */
function MoreOnScroll({
  onMore,
  armKey,
}: {
  onMore: () => void;
  armKey: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const onMoreRef = useRef(onMore);
  useEffect(() => {
    onMoreRef.current = onMore;
  });
  useEffect(() => {
    const el = ref.current;
    const box = el?.parentElement;
    if (!el || !box) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) onMoreRef.current();
      },
      { root: box, rootMargin: "0px 0px 200px 0px" }
    );
    io.observe(el);
    return () => io.disconnect();
  }, [armKey]);
  return <div ref={ref} data-horde="comments-more" aria-hidden="true" />;
}
