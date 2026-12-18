import { createElement, type ReactNode } from "react";
import type { Block } from "./aiMarkdownParse";

/**
 * Fading a streaming reply in as it arrives (`AiMarkdown`'s `streaming`).
 * The reply re-renders whole on every chunk, so what fades is decided against
 * what was on screen before: a block or list item seen for the first time
 * fades as an element, and text added to one already showing fades in spans
 * keyed by where it starts, so later renders keep them (and their running
 * fade) and text already shown never fades again. Text shows at once; only
 * its opacity eases (`.ai-stream-in` in index.css).
 */

/** The fade class (index.css); runs once, when the element mounts. */
export const STREAM_FADE = "ai-stream-in";

/** How long new text keeps its fade markup: longer than the 150ms fade. */
export const SETTLE_MS = 400;

/** A block (or a list item) of a streaming reply as last shown. */
export interface ShownPart {
  text: string;
  /** performance.now() when it first showed. */
  born: number;
  /** Its own fade is over: its element no longer needs the fade class. */
  settled: boolean;
  /** Where each recent arrival starts in `text`, and when it came. */
  arrivals: { from: number; at: number }[];
}

export type Shown = ReadonlyMap<string, ShownPart>;

/** Each block or list item of a reply, keyed as AiMarkdown keys it. */
export function blockParts(blocks: Block[]): [string, string][] {
  return blocks.flatMap((block, i): [string, string][] =>
    "items" in block
      ? block.items.map((item, j) => [`${block.kind}-${i}-${j}`, item])
      : [[`${block.kind}-${i}`, block.text]]
  );
}

/**
 * Where text added since `was` starts, or null. A stream only appends; a
 * rewrite (the final message renumbering `[n]` markers) changes nothing that
 * fades, so the text already shown does not fade again.
 */
function grownFrom(was: string, text: string): number | null {
  return text.length > was.length ? was.length : null;
}

/** What shows after a render: `parts` now, arrivals older than SETTLE_MS dropped. */
export function recordShown(
  prev: Shown,
  parts: [string, string][],
  now: number
): Map<string, ShownPart> {
  const next = new Map<string, ShownPart>();
  for (const [key, text] of parts) {
    const was = prev.get(key);
    if (!was) {
      next.set(key, { text, born: now, settled: false, arrivals: [] });
      continue;
    }
    const arrivals = was.arrivals.filter((a) => now - a.at < SETTLE_MS);
    const from = grownFrom(was.text, text);
    if (from !== null) arrivals.push({ from, at: now });
    next.set(key, {
      text,
      born: was.born,
      settled: now - was.born >= SETTLE_MS,
      arrivals,
    });
  }
  return next;
}

/** Nothing new for SETTLE_MS: every fade is over. */
export function settleShown(shown: Shown): Map<string, ShownPart> {
  return new Map(
    [...shown].map(([key, part]) => [
      key,
      { ...part, settled: true, arrivals: [] },
    ])
  );
}

/**
 * How a part renders now: `element` fades the whole element (it is new),
 * `starts` are where its newer text begins (each gets a fading span).
 */
export function partFade(
  shown: Shown,
  key: string,
  text: string
): { element: boolean; starts: number[] } {
  const part = shown.get(key);
  if (!part) return { element: true, starts: [] };
  const starts = part.arrivals.map((a) => a.from);
  const from = grownFrom(part.text, text);
  if (from !== null) starts.push(from);
  return {
    element: !part.settled,
    starts: [...new Set(starts)]
      .filter((s) => s < text.length)
      .sort((a, b) => a - b),
  };
}

/**
 * `str`, found at `offset` in its part, with the text from each of `starts`
 * on wrapped in a fading span keyed by where it starts.
 */
export function fadeText(
  str: string,
  offset: number,
  starts: readonly number[]
): ReactNode[] {
  const end = offset + str.length;
  if (!starts.length || end <= starts[0]) return [str];
  const out: ReactNode[] = [];
  let pos = Math.max(offset, starts[0]);
  if (pos > offset) out.push(str.slice(0, pos - offset));
  while (pos < end) {
    const next = Math.min(end, starts.find((s) => s > pos) ?? end);
    out.push(
      createElement(
        "span",
        { key: `f-${pos}`, className: STREAM_FADE },
        str.slice(pos - offset, next - offset)
      )
    );
    pos = next;
  }
  return out;
}

/** A link chip or marker spanning `from`–`to`: faded whole when any of it is new. */
export function fadeNode(
  node: ReactNode,
  from: number,
  to: number,
  starts: readonly number[]
): ReactNode {
  if (node == null || !starts.length || to <= starts[0]) return node;
  return createElement(
    "span",
    { key: `f-${from}`, className: STREAM_FADE },
    node
  );
}
