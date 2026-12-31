import { Suspense, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import LoadingIndicator from "../../components/LoadingIndicator";
import PlaybackQueue from "../../components/PlaybackQueue";
import { VideoAiPanel } from "../../components/lazy";
import WatchMeta from "../../components/WatchMeta";
import { useAuth } from "../../context/AuthContext";
import { useShownText } from "../../hooks/useShownText";
import { useToast } from "../../context/ToastContext";
import {
  resolveLibraryChapters,
  stripChapterLines,
  youtubeVideoIdFromUrl,
} from "../../utils";
import type { Video } from "../../types";
import { appSettingsQuery } from "../../queries/app";
import type { WatchAi } from "./useWatchAi";
import CommentsPanel from "./CommentsPanel";
import type { WatchSource } from "./useWatchVideo";

/**
 * Under the title: the AI summary, description, chapters, tags
 * and notes, then the comments, with the playback queue beside them (above
 * them in a narrow window) when the sidebar is not shown.
 */
export default function WatchInfoPanels({
  source,
  ai,
  queueVisible,
  sidebarShown,
  columnBounded,
  onVideoUpdated,
  streamStarted,
  chatInline,
  chatToggle,
  commentsRow,
}: {
  source: WatchSource;
  ai: WatchAi;
  queueVisible: boolean;
  sidebarShown: boolean;
  /** The page column already has a readable width (sidebar or theater). */
  columnBounded: boolean;
  onVideoUpdated: (video: Video) => void;
  /** A stream has started (`useStreamStarted`): its comments may be read. */
  streamStarted: boolean;
  /** Live chat first in the column, above the AI panel (phones, narrow windows). */
  chatInline?: ReactNode;
  /** Brings back a hidden live chat, in the Description row. */
  chatToggle?: ReactNode;
  /** Lays the comments out with what follows them (theater's related
   * column); given in every layout, so the comments keep their place. */
  commentsRow?: (comments: ReactNode) => ReactNode;
}) {
  const { can } = useAuth();
  // Comments are one switch (Settings → Library → Comments) for everyone.
  const commentsOn =
    useQuery(appSettingsQuery()).data?.comments_enabled ?? false;
  const { showToast } = useToast();
  const video = source.kind === "library" ? source.video : null;
  const description =
    source.kind === "library"
      ? source.video.description
      : source.meta.description;
  const shown = useShownText();
  const chapters = (
    video ? resolveLibraryChapters(video) : ai.streamChapters
  ).map((c) => ({ ...c, title: shown(c.title) }));
  const descriptionBody = stripChapterLines(description);
  const showAi = Boolean(ai.target && ai.showAiSection && can("use_ai"));
  const queueBeside = !sidebarShown && queueVisible;
  // An unbounded column is ~116rem wide on 2xl screens: put the AI panel and
  // the description side by side there instead of one narrow column hugging
  // the left edge. Narrower screens keep one column at a readable width.
  const sideBySide = !columnBounded && !queueBeside && showAi;
  // A video saved only to this device (a negative id) has none on the server.
  const comments =
    !commentsOn || (video && video.id < 0) ? null : video ? (
      <CommentsPanel
        key={`video-${video.id}`}
        videoId={video.id}
        streamYoutubeId={null}
      />
    ) : (
      // A broadcast's talk is in YouTube's live chat, not its comments.
      source.kind === "stream" &&
      !source.meta.is_live && (
        <CommentsPanel
          key={`stream-${source.url}`}
          videoId={null}
          streamYoutubeId={youtubeVideoIdFromUrl(source.url)}
          readNow={streamStarted}
        />
      )
    );

  return (
    <div
      className={
        queueBeside
          ? "mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_24rem]"
          : sideBySide
            ? "mt-4 grid max-w-5xl items-start gap-4 2xl:max-w-none 2xl:grid-cols-2"
            : `mt-4 space-y-4 ${columnBounded ? "" : "max-w-5xl"}`
      }
    >
      {/* First, so that Tab reaches it before the comments, which load more as
          it goes through them; beside them where there is room, else on top
          and no higher than a few videos. */}
      {queueBeside && (
        <PlaybackQueue className="max-lg:max-h-80 max-lg:overflow-y-auto lg:sticky lg:top-20 lg:order-last lg:self-start" />
      )}
      <div className={sideBySide ? "contents" : "min-w-0 space-y-4"}>
        {chatInline}
        {showAi && ai.target && (
          <Suspense fallback={<LoadingIndicator className="py-4" />}>
            <VideoAiPanel
              target={ai.target}
              canSummarize={ai.canAiSummarize}
              showToast={showToast}
            />
          </Suspense>
        )}

        <WatchMeta
          description={descriptionBody}
          chapters={chapters}
          queueVisible={queueVisible}
          notes={video ? video.notes : null}
          tags={video ? video.tags : []}
          aiTags={video ? video.ai_tags : []}
          userTags={video ? video.user_tags : []}
          chaptersSource={ai.chaptersSource}
          chapterGenerate={
            ai.showChapterActions
              ? {
                  generating: ai.chapterBusy,
                  hasExisting: ai.hasAiChapters,
                  showGenerate: ai.showChapterGenerate,
                  onGenerate: (force) => void ai.generateChapters(force),
                  error: ai.chapterError,
                }
              : null
          }
          onAddTag={
            video
              ? async (cleaned) => {
                  const updated = await api.updateVideo(video.id, {
                    tags: [...(video.tags || []), cleaned],
                    user_tag: cleaned,
                  });
                  onVideoUpdated(updated);
                }
              : undefined
          }
          onRemoveTag={
            video
              ? async (tag) => {
                  const next = (video.tags || []).filter(
                    (t) => t.toLowerCase() !== tag.toLowerCase()
                  );
                  const updated = await api.updateVideo(video.id, {
                    tags: next,
                  });
                  onVideoUpdated(updated);
                }
              : undefined
          }
          onTagError={(msg) => showToast(msg)}
          headerExtra={chatToggle}
        />

        {commentsRow ? commentsRow(comments) : comments}
      </div>
    </div>
  );
}
