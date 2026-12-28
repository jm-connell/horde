/** Text under a card's picture before a card has been measured (two title lines and a meta line). */
const TEXT_ESTIMATE_PX = 64;
/**
 * How far past the end of the comments the last card may reach, as a share of
 * its height. Without it a card that misses by a few pixels leaves a hole a
 * whole card tall in the column; with it the room left over, in the column or
 * under the comments, is never more than about half a card.
 */
const OVERHANG = 0.5;

export interface BesideInput {
  /** From the top of the card list to the bottom of the comments column. */
  room: number;
  /** The list's width: one card to a row. */
  width: number;
  /** Between two cards. */
  gap: number;
  /** The cards shown now, measured from the list's top. */
  shown: { top: number; height: number }[];
  /** Cards there are. */
  total: number;
  /** The most that fitted at this height when one too many was tried. */
  cap: number | null;
}

/**
 * How many "More like this" cards fit beside the comments: as many as the room
 * takes, the last reaching no more than half its height past their bottom. A
 * card not yet shown is assumed as tall as the tallest shown (or, with none
 * shown, a picture and its text).
 */
export function besideCount({
  room,
  width,
  gap,
  shown,
  total,
  cap,
}: BesideInput): number {
  if (room <= 0 || total === 0) return 0;
  let count = shown.length;
  while (
    count > 0 &&
    shown[count - 1].top + shown[count - 1].height * (1 - OVERHANG) > room + 1
  ) {
    count -= 1;
  }
  if (count < shown.length) return Math.min(count, total);
  const card = shown.length
    ? Math.max(...shown.map((s) => s.height))
    : (width * 9) / 16 + TEXT_ESTIMATE_PX;
  const last = shown[shown.length - 1];
  const used = last ? last.top + last.height + gap : 0;
  const more =
    card > 0
      ? Math.max(
          0,
          Math.floor((room - used + gap + card * OVERHANG) / (card + gap))
        )
      : 0;
  const next = Math.min(total, count + more);
  return cap == null ? next : Math.min(next, cap);
}

/**
 * The least the comment threads are squeezed to (unless already shorter) to
 * end level with a card: past it the column ends below the last card.
 */
const MIN_THREADS_PX = 192;

export interface ThreadsFitInput {
  /** The comment threads' own height (0: none shown). */
  threads: number;
  /** The height of the comments in them: they grow no taller. */
  content: number;
  /** As for `besideCount`, with the threads at their own height. */
  room: number;
  /** As for `besideCount`. */
  shown: { top: number; height: number }[];
  /** How many cards stay beside the comments (`besideCount`). */
  count: number;
}

/**
 * The most height for the comment threads, so the comments column ends level
 * with the last card beside it, or null for their own. The threads scroll, so
 * they take up the room (at most about half a card) that whole cards leave,
 * shorter or taller; taller only as far as they have comments to show (a short
 * list is not padded: the last card may then reach past it, as `besideCount`
 * allows).
 */
export function threadsFit({
  threads,
  content,
  room,
  shown,
  count,
}: ThreadsFitInput): number | null {
  if (threads <= 0 || count === 0 || count > shown.length) return null;
  const last = shown[count - 1];
  const level = threads + last.top + last.height - room;
  return Math.max(Math.min(level, content), Math.min(threads, MIN_THREADS_PX));
}
