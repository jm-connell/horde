import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { besideCount, threadsFit } from "./theaterRelatedFit";

const HEADING = "text-xs font-semibold uppercase tracking-wide text-gray-400";
/** The comment threads' most height, read by `CommentsPanel`. */
const THREADS_FIT = "--horde-comments-fit";

/**
 * Theater: "More like this" is a grid of four cards to a row. The comments
 * (and the actions under them) take the first three columns, so the cards
 * fill the fourth for as far as the comments reach (`besideCount`) and all
 * four under them, every card the same size. The comment threads then grow
 * or shrink so the comments end level with the last card (`threadsFit`).
 * Under `lg` every card goes under the comments.
 *
 * Every layout of the watch page renders the comments through this, with
 * `columns` off outside theater, so they keep their place (and what they
 * loaded) when theater or the queue comes and goes.
 */
export default function TheaterRelated({
  columns,
  main,
  cards,
  footer,
}: {
  /** Theater's two columns; off, just `main`. */
  columns: boolean;
  main: ReactNode;
  /** The cards, keyed, in order. */
  cards: ReactNode[];
  /** After the cards (the infinite-scroll sentinel). */
  footer?: ReactNode;
}) {
  const mainRef = useRef<HTMLDivElement>(null);
  const sideRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [beside, setBeside] = useState(0);
  const total = cards.length;
  // How many fitted the last time one too many was tried, at what height of
  // the comments and width of the column: cards of uneven height must not
  // flip back and forth.
  const capRef = useRef<{
    height: number;
    width: number;
    count: number;
  } | null>(null);

  useLayoutEffect(() => {
    const mainEl = mainRef.current;
    const side = sideRef.current;
    const list = listRef.current;
    if (!mainEl || !side || !list) return;
    const fit = () => {
      // Measured at the threads' own height, which the fit below changes
      // (kept where they were scrolled to).
      const threads = mainEl.querySelector<HTMLElement>(
        "[data-horde='comment-threads-scroll']"
      );
      const scrolled = threads?.scrollTop ?? 0;
      mainEl.style.removeProperty(THREADS_FIT);
      if (side.getClientRects().length === 0) {
        setBeside(0);
        return;
      }
      const mainBox = mainEl.getBoundingClientRect();
      const listBox = list.getBoundingClientRect();
      // Where the cards are laid out, not where they show: they slide in
      // (`ui-card-enter`), and the end of that moves nothing to measure again.
      const shown = Array.from(
        list.children as HTMLCollectionOf<HTMLElement>,
        (el) => ({
          top: el.offsetTop - (el.offsetParent === list ? 0 : list.offsetTop),
          height: el.offsetHeight,
        })
      );
      const cap = capRef.current;
      const room = mainBox.bottom - listBox.top;
      const next = besideCount({
        room,
        width: listBox.width,
        gap: parseFloat(getComputedStyle(list).rowGap) || 0,
        shown,
        total,
        cap:
          cap && cap.height === mainBox.height && cap.width === listBox.width
            ? cap.count
            : null,
      });
      const most = threadsFit({
        threads: threads?.getBoundingClientRect().height ?? 0,
        content: threads?.scrollHeight ?? 0,
        room,
        shown,
        count: next,
      });
      if (threads && most !== null) {
        mainEl.style.setProperty(THREADS_FIT, `${most}px`);
        threads.scrollTop = scrolled;
      }
      if (next < shown.length) {
        capRef.current = {
          height: mainBox.height,
          width: listBox.width,
          count: next,
        };
      }
      setBeside(next);
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(mainEl);
    ro.observe(side);
    return () => ro.disconnect();
  }, [total, columns]);

  const rest = cards.slice(beside);
  return (
    <>
      <div
        className={columns ? "grid items-start gap-3 lg:grid-cols-4" : "grid"}
      >
        <div
          ref={mainRef}
          className={`min-w-0 ${columns ? "lg:col-span-3" : ""}`}
        >
          {main}
        </div>
        <div
          ref={sideRef}
          className={columns ? "hidden min-w-0 lg:block" : "hidden"}
        >
          {/* Kept while empty (invisible) so the room for cards is known.
              The height of the Comments heading row, so the cards start
              level with the comments box. */}
          <h3
            aria-hidden={beside === 0 ? true : undefined}
            className={`py-2 ${HEADING} ${beside === 0 ? "invisible" : ""}`}
          >
            More like this
          </h3>
          <div ref={listRef} data-horde="related-beside" className="grid gap-3">
            {cards.slice(0, beside)}
          </div>
        </div>
      </div>
      {rest.length > 0 && (
        // After cards beside the comments, the next rows of the same grid.
        <div className={beside === 0 ? "mt-6" : "mt-3"}>
          {beside === 0 && (
            <h3 className={`mb-3 ${HEADING}`}>More like this</h3>
          )}
          <div
            data-horde="related-under"
            className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4"
          >
            {rest}
          </div>
        </div>
      )}
      {footer}
    </>
  );
}
