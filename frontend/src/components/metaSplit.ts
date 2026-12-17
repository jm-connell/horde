import type { CSSProperties } from "react";

/**
 * The watch page's description | 1rem gutter | chapters columns at `lg`, sized
 * by the split the user dragged (`metaSplit`).
 */
export const META_SPLIT_COLUMNS =
  "lg:grid-cols-[minmax(0,var(--meta-desc,1.75fr))_1rem_minmax(12rem,var(--meta-ch,0.85fr))]";

/** The saved split (the description's share), as the columns' variables. */
export function metaSplitStyle(
  split: number | null
): CSSProperties | undefined {
  return split == null
    ? undefined
    : ({
        "--meta-desc": `${split}fr`,
        "--meta-ch": `${1 - split}fr`,
      } as CSSProperties);
}
