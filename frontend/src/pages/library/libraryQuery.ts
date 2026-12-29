import type { VideoFilters } from "../../queries/videos";
import type { LibrarySort, LibrarySortState } from "../../hooks/useLibrarySort";

/** What the address bar says the library should show. */
export interface LibraryParams {
  channel: string | null;
  tag: string | null;
  /** An old link opened a channel on its `feed` tab, which is now a setting. */
  legacyFeedTab: boolean;
  /** Only the videos whose file is not on disk (`?missing=1`, after a restore). */
  missing: boolean;
}

export function readLibraryParams(params: URLSearchParams): LibraryParams {
  const channel = params.get("channel") || null;
  return {
    channel,
    tag: params.get("tag"),
    legacyFeedTab: params.get("tab") === "feed" && Boolean(channel),
    missing: params.get("missing") === "1",
  };
}

export function withoutTabParam(params: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("tab");
  return next;
}

/** The address with `channel` open (null: none), or null when it already says so. */
export function withChannel(
  params: URLSearchParams,
  channel: string | null
): URLSearchParams | null {
  if (readLibraryParams(params).channel === channel) return null;
  const next = withoutTabParam(params);
  // Opening another channel starts without the tag the old address named.
  next.delete("tag");
  if (channel) next.set("channel", channel);
  else next.delete("channel");
  return next;
}

/** The sort in force when the user has not picked one (recently). */
export function defaultSortState(
  defaultSort: LibrarySort,
  seed: number
): LibrarySortState {
  return {
    sort: defaultSort,
    order: "desc",
    randomSeed: defaultSort === "random" ? seed : undefined,
  };
}

/** Picking a sort: size starts largest first, random draws a fresh shuffle. */
export function sortAfterChange(
  current: LibrarySortState,
  nextSort: LibrarySort,
  now: number
): LibrarySortState {
  return {
    sort: nextSort,
    order: nextSort === "file_size" ? "desc" : current.order,
    randomSeed: nextSort === "random" ? now : undefined,
  };
}

/** The direction button: flips the order, or reshuffles a random sort. */
export function sortAfterToggle(
  current: LibrarySortState,
  now: number
): LibrarySortState {
  if (current.sort === "random") {
    return { sort: current.sort, order: current.order, randomSeed: now };
  }
  return {
    sort: current.sort,
    order: current.order === "desc" ? "asc" : "desc",
  };
}

export function buildVideoFilters(input: {
  search: string;
  channel: string | null;
  tag: string | null;
  missing: boolean;
  sort: LibrarySortState["sort"];
  order: LibrarySortState["order"];
  randomSeed: number | undefined;
}): VideoFilters {
  return {
    q: input.search || undefined,
    channel: input.channel || undefined,
    tag: input.tag || undefined,
    missing: input.missing || undefined,
    sort: input.sort,
    order: input.order,
    seed: input.sort === "random" ? input.randomSeed : undefined,
  };
}
