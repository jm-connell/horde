/**
 * The digit wheels of `RollingNumber`. Each digit slot shows one cell of a
 * column that holds 0–9 three times over (`CELLS`); a digit at rest sits in the
 * middle run (`REST` + digit), so a roll can go up to nine cells either way and
 * still land on a drawn cell. After a roll the wheel snaps back to the middle
 * run, which shows the same digit.
 */

/** Cells in a wheel: 0–9, three times. */
export const CELLS = 30;
/** Where the middle run starts (a digit at rest sits at `REST + digit`). */
export const REST = 10;

/**
 * The cell a wheel at `pos` turns to for `digit`: forward (up the digits,
 * through 9 to 0) when the number went up, backward when it went down.
 * `animate` is false when that cell is off the wheel (rolls that pile up
 * faster than they finish), and the wheel jumps to the middle run instead.
 */
export function rollTo(
  pos: number,
  digit: number,
  up: boolean
): { pos: number; animate: boolean } {
  const shown = ((pos % 10) + 10) % 10;
  if (shown === digit) return { pos, animate: false };
  const step = up ? (digit - shown + 10) % 10 : -((shown - digit + 10) % 10);
  const next = pos + step;
  if (next < 0 || next >= CELLS) return { pos: REST + digit, animate: false };
  return { pos: next, animate: true };
}

/** One character of a formatted number: a digit wheel or fixed text. */
export interface Slot {
  /** Counted from the right, so the units keep their slot as numbers grow. */
  key: number;
  char: string;
  digit: number | null;
}

/** "9,776 watching" as slots: digits to roll, everything else fixed. */
export function slots(text: string): Slot[] {
  const chars = Array.from(text);
  return chars.map((char, i) => ({
    key: chars.length - 1 - i,
    char,
    digit: char >= "0" && char <= "9" ? Number(char) : null,
  }));
}

/** "42%": a `RollingNumber` format for whole percentages. */
export const percentText = (n: number) => `${n}%`;
export const secondsText = (n: number) => `${n}s`;
