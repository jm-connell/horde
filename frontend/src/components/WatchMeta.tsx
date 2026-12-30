import { useEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { Link } from "react-router-dom";
import ChaptersList from "./ChaptersList";
import Collapse from "./Collapse";
import LinkifiedText from "./LinkifiedText";
import { META_SPLIT_COLUMNS, metaSplitStyle } from "./metaSplit";
import OverlayScrollThumb from "./OverlayScrollThumb";
import ResizeHandle from "./ResizeHandle";
import { remPx, useAnimatedClipHeight } from "../hooks/useAnimatedClipHeight";
import { useIsMobile } from "../hooks/useIsMobile";
import {
  clampPanelHeight,
  panelHeightRange,
  usePanelSize,
} from "../hooks/usePanelSize";
import { useAuth } from "../context/AuthContext";
import { useSettings } from "../hooks/useSettings";
import type { Chapter } from "../utils";
import { withoutLinks } from "../utils/withoutLinks";
import { ChevronIcon, CloseIcon } from "./icons";

const COLLAPSED_REM_SIDE = 12;
const COLLAPSED_REM_STACKED = 7.5;
const TOGGLE_INSET = "pr-24";
/** Smallest collapsed height a drag can set, in rem. */
const MIN_CLIP_REM = 3;
/** Narrowest the description and chapters columns can be dragged, in rem. */
const MIN_DESCRIPTION_REM = 20;
const MIN_CHAPTERS_REM = 12;
/** The 1rem gutter between them, which holds the split handle. */
const SPLIT_GUTTER_REM = 1;
/** Tailwind's `lg`, where the description and chapters sit side by side. */
const TWO_COLUMN_QUERY = "(min-width: 1024px)";

/** Jump back so the description box sits just under the sticky nav. */
function scrollToBoxTop(box: HTMLElement) {
  const nav = document.querySelector("[data-horde='nav']");
  const navH =
    nav instanceof HTMLElement ? nav.getBoundingClientRect().height : 80;
  const top = box.getBoundingClientRect().top;
  if (top >= navH + 8) return;
  window.scrollTo({
    top: Math.max(0, window.scrollY + top - navH - 8),
    behavior: "auto",
  });
}

export type WatchMetaProps = {
  description: string | null | undefined;
  chapters: Chapter[];
  /** When true, side-by-side layout is suppressed (e.g. queue sidebar visible). */
  queueVisible?: boolean;
  /** Library-only: personal notes. */
  notes?: string | null;
  /** Library-only: combined tags list. */
  tags?: string[];
  aiTags?: string[];
  userTags?: string[];
  onAddTag?: (tag: string) => Promise<void> | void;
  onRemoveTag?: (tag: string) => Promise<void> | void;
  onTagError?: (message: string) => void;
  /** How the visible chapter list was resolved. */
  chaptersSource?: "description" | "source" | "ai" | null;
  /** Library-only: generate AI chapters when description/source have none. */
  chapterGenerate?: {
    generating: boolean;
    hasExisting: boolean;
    onGenerate: (force: boolean) => void;
    error?: string | null;
    /** When false, hide the header Generate control (auto-on-download). */
    showGenerate?: boolean;
  } | null;
  /** At the end of the Description row (the button that brings back a hidden live chat). */
  headerExtra?: ReactNode;
};

function DescriptionBoxToggle({
  expanded,
  onToggle,
  corner,
  buttonRef,
}: {
  expanded: boolean;
  onToggle: () => void;
  corner: "top" | "bottom";
  buttonRef?: Ref<HTMLButtonElement>;
}) {
  const label = expanded ? "Collapse description" : "Expand description";
  return (
    <button
      type="button"
      onClick={onToggle}
      ref={buttonRef}
      className={`absolute right-3 z-2 flex h-8 min-w-8 items-center justify-end text-muted hover:text-accent ${
        corner === "top" ? "top-0" : "bottom-0"
      }`}
      aria-label={label}
      aria-expanded={expanded}
    >
      <svg
        viewBox="0 0 24 24"
        className={`h-[18px] w-[18px] shrink-0 transition-transform duration-300 ease-fluid ${
          expanded ? "rotate-180" : ""
        }`}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
      >
        <path d="m6 9 6 6 6-6" />
      </svg>
    </button>
  );
}

const SUBTLE_ACTION =
  "ui-panel ui-interactive shrink-0 rounded-lg border border-ink-700 bg-ink-950 px-2.5 py-1 text-xs text-gray-300 hover:border-accent hover:text-accent disabled:opacity-50";

function SubtleActionButton({
  children,
  disabled,
  onClick,
}: {
  children: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={SUBTLE_ACTION}
    >
      {children}
    </button>
  );
}

/**
 * Shared description + chapters chrome for library and streamed watch pages.
 * Description text is clipped until the corner expand control. Tags/notes sit
 * at the end of that text, inside the box, only after it is expanded. The
 * chapters panel follows the same expanded state and grows to its own content
 * height (it does not stretch to the description).
 */
export default function WatchMeta({
  description,
  chapters,
  queueVisible = false,
  notes = null,
  tags = [],
  aiTags = [],
  userTags = [],
  onAddTag,
  onRemoveTag,
  onTagError,
  chaptersSource = null,
  chapterGenerate = null,
  headerExtra = null,
}: WatchMetaProps) {
  const [settings, updateSettings] = useSettings();
  const [extrasOpen, setExtrasOpen] = useState(false);
  const [boxExpanded, setBoxExpanded] = useState(false);
  const [wide, setWide] = useState(
    () => window.matchMedia(TWO_COLUMN_QUERY).matches
  );
  useEffect(() => {
    const mql = window.matchMedia(TWO_COLUMN_QUERY);
    const onChange = () => setWide(mql.matches);
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);
  const [tagDraft, setTagDraft] = useState("");
  const isMobile = useIsMobile();

  const hideLinks = useAuth().user?.hide_youtube_links;
  const shown = hideLinks ? withoutLinks(description ?? "") : description;
  const descriptionBody = (shown ?? "").trim() ? shown : null;
  const hasTags = tags.length > 0 || aiTags.length > 0 || userTags.length > 0;
  const showLibraryExtras = !!(notes || hasTags);
  const showDescriptionText = settings.showDescription && !!descriptionBody;
  const showDescriptionPanel =
    settings.showDescription && !!(descriptionBody || showLibraryExtras);
  const metaSideBySide =
    chapters.length > 0 && showDescriptionPanel && !queueVisible;
  const hasExtras = !!(notes || hasTags || onAddTag);
  const extrasLabel = hasTags || onAddTag ? "tags" : "notes";

  const panelRef = useRef<HTMLDivElement>(null);
  const clipRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const topToggleRef = useRef<HTMLButtonElement>(null);
  // Heights the user dragged the collapsed boxes to, one per layout; the
  // description and the chapters beside it share one so the row stays even.
  const sideHeight = usePanelSize("metaSide");
  const stackedHeight = usePanelSize("metaStacked");
  const [clipPx, setClipPx, commitClipPx] = metaSideBySide
    ? sideHeight
    : stackedHeight;
  const [split, setSplit, commitSplit] = usePanelSize("metaSplit");
  const collapsedRem =
    clipPx != null && !isMobile
      ? clipPx / remPx(1)
      : metaSideBySide
        ? COLLAPSED_REM_SIDE
        : COLLAPSED_REM_STACKED;
  const heightResize = isMobile
    ? null
    : {
        toValue: (start: number, delta: number) =>
          clampPanelHeight(start + delta, MIN_CLIP_REM),
        onChange: setClipPx,
        onCommit: commitClipPx,
        onReset: () => commitClipPx(null),
        ...panelHeightRange(MIN_CLIP_REM),
      };

  /** Width the two columns share (the grid minus the gutter). */
  const splitTotal = () =>
    (gridRef.current?.getBoundingClientRect().width ?? 0) -
    remPx(SPLIT_GUTTER_REM);
  const splitStart = () => {
    const total = splitTotal();
    const desc = panelRef.current?.getBoundingClientRect().width ?? 0;
    return total > 0 ? desc / total : 0.5;
  };
  const splitToValue = (start: number, delta: number) => {
    const total = splitTotal();
    if (total <= 0) return start;
    const min = remPx(MIN_DESCRIPTION_REM) / total;
    const max = 1 - remPx(MIN_CHAPTERS_REM) / total;
    const next = (start * total + delta) / total;
    return Math.round(Math.min(Math.max(next, min), max) * 1000) / 1000;
  };
  const splitStyle = isMobile ? undefined : metaSplitStyle(split);

  useAnimatedClipHeight(clipRef, boxExpanded, collapsedRem, descriptionBody);

  const toggleBox = (next: boolean) => {
    if (!next) {
      if (panelRef.current) scrollToBoxTop(panelRef.current);
      topToggleRef.current?.focus({ preventScroll: true });
      setExtrasOpen(false);
    } else {
      if (clipRef.current) clipRef.current.scrollTop = 0;
    }
    setBoxExpanded(next);
  };

  const showGenerateHeader =
    !!chapterGenerate &&
    !chapterGenerate.hasExisting &&
    chapterGenerate.showGenerate !== false;
  const showAiChapterChrome = chapters.length > 0 && chaptersSource === "ai";

  if (!showDescriptionPanel && chapters.length === 0 && !showGenerateHeader) {
    // Nothing to describe, but the row may still hold a control (Show live chat).
    const extraRow = headerExtra ? (
      <div className="flex justify-end py-2">{headerExtra}</div>
    ) : null;
    if (!settings.showDescription && notes) {
      return (
        <>
          {extraRow}
          <div className="ui-panel rounded-xl border border-accent/30 bg-accent/5 p-4 ring-1 ring-ink-700">
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-accent">
              Your notes
            </h3>
            <p className="whitespace-pre-wrap text-sm text-gray-300">
              <LinkifiedText text={notes} />
            </p>
          </div>
        </>
      );
    }
    return extraRow;
  }

  const tagItems = [
    ...aiTags.map((t) => ({ tag: t, kind: "ai" as const })),
    ...userTags.map((t) => ({ tag: t, kind: "user" as const })),
    ...tags
      .filter((t) => {
        const lower = t.toLowerCase();
        return (
          !aiTags.some((a) => a.toLowerCase() === lower) &&
          !userTags.some((u) => u.toLowerCase() === lower)
        );
      })
      .map((t) => ({ tag: t, kind: "meta" as const })),
  ];

  const extrasBlock = (
    <>
      {descriptionBody && hasExtras && (
        <button
          type="button"
          onClick={() => setExtrasOpen((v) => !v)}
          className="ui-panel-toggle ui-interactive mt-2 shrink-0 text-xs font-medium text-accent outline-hidden focus:outline-hidden"
        >
          <span className="ui-panel-toggle-press inline-flex transition-transform">
            {extrasOpen ? `Hide ${extrasLabel}` : `Show ${extrasLabel}`}
          </span>
        </button>
      )}
      {notes && (
        <Collapse open={extrasOpen || !descriptionBody}>
          <div
            className={
              descriptionBody ? "mt-4 border-t border-ink-700 pt-4" : ""
            }
          >
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-accent">
              Your notes
            </h3>
            <p className="whitespace-pre-wrap text-sm text-gray-300">
              <LinkifiedText text={notes} />
            </p>
          </div>
        </Collapse>
      )}
      {(hasTags || onAddTag) && (
        <Collapse open={extrasOpen || !descriptionBody}>
          <div
            className={
              descriptionBody || notes
                ? "mt-4 border-t border-ink-700 pt-4"
                : ""
            }
          >
            <div className="flex flex-wrap items-center gap-1.5">
              {tagItems.map(({ tag, kind }) => (
                <span
                  key={`${kind}-${tag}`}
                  className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs ${
                    kind === "ai"
                      ? "border-accent/40 bg-accent/10 text-accent"
                      : kind === "user"
                        ? "border-warning/40 bg-warning/10 text-warning"
                        : "ui-panel border-ink-700 bg-ink-900 text-gray-300"
                  }`}
                  title={
                    kind === "ai"
                      ? "AI tag"
                      : kind === "user"
                        ? "Your tag"
                        : "Metadata tag"
                  }
                >
                  <Link
                    to={`/?tag=${encodeURIComponent(tag)}`}
                    className="hover:underline"
                  >
                    #{tag}
                  </Link>
                  {onRemoveTag && (
                    <button
                      type="button"
                      className="ml-0.5 text-[10px] opacity-60 hover:opacity-100"
                      title="Remove tag"
                      onClick={() => {
                        void Promise.resolve(onRemoveTag(tag)).catch(() =>
                          onTagError?.("Could not remove tag")
                        );
                      }}
                    >
                      <CloseIcon />
                    </button>
                  )}
                </span>
              ))}
              {onAddTag && (
                <form
                  className="inline-flex items-center gap-1.5"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const cleaned = tagDraft.trim();
                    if (!cleaned) return;
                    const exists = tags.some(
                      (t) => t.toLowerCase() === cleaned.toLowerCase()
                    );
                    if (exists) {
                      setTagDraft("");
                      return;
                    }
                    void Promise.resolve(onAddTag(cleaned))
                      .then(() => setTagDraft(""))
                      .catch(() => onTagError?.("Could not add tag"));
                  }}
                >
                  <input
                    value={tagDraft}
                    onChange={(e) => setTagDraft(e.target.value)}
                    placeholder="Add tag…"
                    className="ui-panel w-28 max-w-36 rounded-lg border border-ink-700 bg-ink-950 px-2.5 py-1 text-xs text-gray-100 outline-hidden focus:border-accent"
                  />
                  <button
                    type="submit"
                    className="ui-panel ui-interactive shrink-0 rounded-lg border border-ink-700 bg-ink-900 px-2.5 py-1 text-xs text-gray-300 hover:border-accent hover:text-accent"
                  >
                    +
                  </button>
                </form>
              )}
            </div>
          </div>
        </Collapse>
      )}
    </>
  );

  const runChapterAction = (force: boolean) => {
    if (showDescriptionText && !settings.descriptionExpanded) {
      updateSettings({ descriptionExpanded: true });
    }
    chapterGenerate?.onGenerate(force);
  };

  const showChapterActions = showGenerateHeader || showAiChapterChrome;
  // The AI note and (re)generate buttons label the chapters. When the
  // chapters stack under the description they go right over the list; in
  // the two-column layout the header row's right end is already over them.
  const actionsOverList =
    showChapterActions &&
    chapters.length > 0 &&
    showDescriptionPanel &&
    !(metaSideBySide && wide);
  const chapterActions = showChapterActions ? (
    <div className="flex shrink-0 items-center gap-2">
      {showAiChapterChrome && (
        <p className="text-[10px] leading-none text-muted">
          AI generated chapters (experimental)
        </p>
      )}
      {showGenerateHeader && chapterGenerate && (
        <SubtleActionButton
          disabled={chapterGenerate.generating}
          onClick={() => runChapterAction(false)}
        >
          {chapterGenerate.generating ? "Generating…" : "Generate chapters"}
        </SubtleActionButton>
      )}
      {chapterGenerate?.hasExisting && (
        <SubtleActionButton
          disabled={chapterGenerate.generating}
          onClick={() => runChapterAction(true)}
        >
          {chapterGenerate.generating ? "Generating…" : "Regenerate"}
        </SubtleActionButton>
      )}
    </div>
  ) : null;
  const chapterError =
    chapterGenerate?.error &&
    (showGenerateHeader || chapterGenerate.hasExisting) ? (
      <p className="pb-1 text-right text-[10px] text-warning">
        {chapterGenerate.error}
      </p>
    ) : null;

  const metaBody = (
    <div
      ref={gridRef}
      style={metaSideBySide ? splitStyle : undefined}
      className={
        metaSideBySide
          ? // The middle 1rem column is the gutter, holding the split handle.
            `grid items-start gap-4 ${META_SPLIT_COLUMNS} lg:gap-x-0`
          : undefined
      }
    >
      {showDescriptionPanel && (
        <div
          ref={panelRef}
          className={
            metaSideBySide
              ? "ui-panel group isolate relative flex min-h-0 scroll-mt-20 flex-col overflow-hidden rounded-xl border border-ink-700 bg-ink-900 ring-1 ring-ink-700 [overflow-anchor:none]"
              : "ui-panel group isolate relative min-h-0 scroll-mt-20 overflow-hidden rounded-xl border border-ink-700 bg-ink-900 ring-1 ring-ink-700 [overflow-anchor:none]"
          }
        >
          {descriptionBody && (
            <div className="relative min-h-0">
              <div ref={clipRef} className="horde-meta-scrollbar min-h-0">
                <div className={`px-4 py-3 ${TOGGLE_INSET}`}>
                  <p className="whitespace-pre-wrap text-sm text-gray-300">
                    <LinkifiedText text={descriptionBody} />
                  </p>
                  {boxExpanded ? extrasBlock : null}
                </div>
              </div>
              <OverlayScrollThumb
                scrollRef={clipRef}
                revision={`${boxExpanded}-${descriptionBody}`}
              />
            </div>
          )}
          {!descriptionBody && hasExtras && (
            <div className="px-4 py-3">{extrasBlock}</div>
          )}
          {descriptionBody && (
            <>
              <DescriptionBoxToggle
                expanded={boxExpanded}
                onToggle={() => toggleBox(!boxExpanded)}
                corner="top"
                buttonRef={topToggleRef}
              />
              {boxExpanded && (
                <DescriptionBoxToggle
                  expanded
                  onToggle={() => toggleBox(false)}
                  corner="bottom"
                />
              )}
              {heightResize && !boxExpanded && (
                <ResizeHandle
                  axis="y"
                  label="Resize description"
                  className="absolute inset-x-0 bottom-0 h-2.5"
                  getStart={() =>
                    clipRef.current?.getBoundingClientRect().height ?? 0
                  }
                  {...heightResize}
                  onCommit={(value) => {
                    // Dragged far enough to show all the text: that is
                    // expanded, and collapsing goes back to the default size.
                    const clip = clipRef.current;
                    if (clip && value >= clip.scrollHeight - 1) {
                      commitClipPx(null);
                      toggleBox(true);
                    } else {
                      commitClipPx(value);
                    }
                  }}
                />
              )}
            </>
          )}
        </div>
      )}
      {metaSideBySide &&
        (isMobile ? (
          <div className="hidden lg:block" aria-hidden />
        ) : (
          <ResizeHandle
            axis="x"
            label="Resize description and chapters"
            className="hidden self-stretch lg:flex"
            getStart={splitStart}
            toValue={splitToValue}
            onChange={setSplit}
            onCommit={commitSplit}
            onReset={() => commitSplit(null)}
            valueMin={0}
            valueMax={1}
          />
        ))}
      {chapters.length > 0 && (
        <div className="min-w-0">
          {actionsOverList && (
            <div
              className={`flex flex-col items-end ${metaSideBySide ? "pb-2" : "py-2"}`}
            >
              {chapterActions}
              {chapterError}
            </div>
          )}
          <ChaptersList
            chapters={chapters}
            expanded={boxExpanded}
            collapsedRem={collapsedRem}
            resize={heightResize}
          />
        </div>
      )}
    </div>
  );

  const headerRow =
    showDescriptionText ||
    (showChapterActions && !actionsOverList) ||
    headerExtra ? (
      <div>
        <div
          className={`flex flex-wrap items-center gap-x-3 gap-y-1 py-2 ${
            showDescriptionText ? "justify-between" : "justify-end"
          }`}
        >
          {showDescriptionText && (
            <button
              type="button"
              onClick={() =>
                updateSettings({
                  descriptionExpanded: !settings.descriptionExpanded,
                })
              }
              className="ui-panel-toggle ui-interactive flex min-w-0 flex-1 items-center gap-2 text-xs font-semibold uppercase tracking-wide text-gray-400 hover:text-accent"
            >
              <span className="ui-panel-toggle-press inline-flex items-center gap-2 transition-transform">
                <span>Description</span>
                <ChevronIcon
                  className={`transition-transform duration-200 ease-fluid ${settings.descriptionExpanded ? "rotate-180" : ""}`}
                />
              </span>
            </button>
          )}
          {headerExtra}
          {!actionsOverList && chapterActions}
        </div>
        {!actionsOverList && chapterError}
      </div>
    ) : null;

  if (!showDescriptionText) {
    return (
      <div>
        {headerRow}
        {metaBody}
      </div>
    );
  }

  return (
    // Folded to its heading row, it sits a little closer to what follows.
    <div
      className={`transition-[margin] duration-300 ease-fluid ${settings.descriptionExpanded ? "" : "-mb-2"}`}
    >
      {headerRow}
      <Collapse open={settings.descriptionExpanded}>{metaBody}</Collapse>
    </div>
  );
}
