/** HTTP Range math for serving chunked offline media. Pure; unit tested. */

export interface ByteRange {
  start: number;
  /** Inclusive. */
  end: number;
}

/**
 * The most bytes one answer holds, so the worker never loads a whole video into
 * memory (on an iPhone a long one then never plays). A shorter 206 than was asked
 * for is valid: the player reads `Content-Range` and asks for the rest.
 */
export const RANGE_MAX = 8 * 1024 * 1024;

/**
 * Parse a single-range `Range` header against a known size, keeping at most
 * `rangeMax` bytes of it: Chrome leaves the end open (`bytes=0-`), Safari names
 * the last byte of the file.
 * Returns null when absent/unsupported (serve 200), "invalid" for 416.
 */
export function parseRange(
  header: string | null,
  size: number,
  rangeMax = RANGE_MAX
): ByteRange | null | "invalid" {
  if (!header) return null;
  const m = /^bytes=(\d*)-(\d*)$/.exec(header.trim());
  if (!m) return null;
  const [, a, b] = m;
  if (a === "" && b === "") return "invalid";
  let start: number;
  let end = size - 1;
  if (a === "") {
    // Suffix range: last N bytes.
    const n = Number(b);
    if (n === 0) return "invalid";
    start = Math.max(0, size - n);
  } else {
    start = Number(a);
    if (start >= size) return "invalid";
    if (b !== "") end = Math.min(end, Number(b));
    if (end < start) return "invalid";
  }
  return { start, end: Math.min(end, start + rangeMax - 1) };
}

export interface ChunkSlice {
  index: number;
  /** Offset within the chunk, inclusive. */
  from: number;
  /** Offset within the chunk, exclusive. */
  to: number;
}

/** Which chunks (and which bytes of each) cover `range`. */
export function chunkSlices(range: ByteRange, chunkSize: number): ChunkSlice[] {
  const out: ChunkSlice[] = [];
  const first = Math.floor(range.start / chunkSize);
  const last = Math.floor(range.end / chunkSize);
  for (let i = first; i <= last; i++) {
    const chunkStart = i * chunkSize;
    out.push({
      index: i,
      from: Math.max(range.start, chunkStart) - chunkStart,
      to: Math.min(range.end + 1, chunkStart + chunkSize) - chunkStart,
    });
  }
  return out;
}

/** `bytes 0-99/1234` → total 1234. */
export function contentRangeTotal(header: string | null): number | null {
  if (!header) return null;
  const m = /\/(\d+)\s*$/.exec(header);
  return m ? Number(m[1]) : null;
}
