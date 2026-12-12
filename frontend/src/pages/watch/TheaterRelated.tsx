import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { META_SPLIT_COLUMNS, metaSplitStyle } from "../../components/metaSplit";
import { usePanelSize } from "../../hooks/usePanelSize";
import { besideCount } from "./theaterRelatedFit";

const HEADING = "text-xs font-semibold uppercase tracking-wide text-gray-400";

/**
 * Theater: the comments (and the actions under them) in the description's
 * column, "More like this" beside them in the chapters' column for as far as
 * the comments reach, and the rest of it across the whole width under them.
 * Under `lg` there is one column and every card goes under the comments.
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
  const [split] = usePanelSize("metaSplit");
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
      if (side.getClientRects().length === 0) {
        setBeside(0);
        return;
      }
      const mainBox = mainEl.getBoundingClientRect();
      const listBox = list.getBoundingClientRect();
      const shown = Array.from(list.children, (el) =>
        el.getBoundingClientRect()
      );
      const cap = capRef.current;
      const next = besideCount({
        room: mainBox.bottom - listBox.top,
        width: listBox.width,
        gap: parseFloat(getComputedStyle(list).rowGap) || 0,
        shown: shown.map((r) => ({
          top: r.top - listBox.top,
          height: r.height,
        })),
        total,
        cap:
          cap && cap.height === mainBox.height && cap.width === listBox.width
            ? cap.count
            : null,
      });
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
        style={metaSplitStyle(split)}
        className={
          columns
            ? `grid items-start gap-4 ${META_SPLIT_COLUMNS} lg:gap-x-0`
            : "grid"
        }
      >
        <div ref={mainRef} className="min-w-0">
          {main}
        </div>
        <div className={columns ? "hidden lg:block" : "hidden"} aria-hidden />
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
        <div className="mt-6">
          {beside === 0 && (
            <h3 className={`mb-3 ${HEADING}`}>More like this</h3>
          )}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
            {rest}
          </div>
        </div>
      )}
      {footer}
    </>
  );
}
