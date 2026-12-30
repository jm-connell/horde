import type { VideoFilters } from "../../queries/videos";
import type { LibrarySort, LibrarySortState } from "../../hooks/useLibrarySort";

/** What the address bar says the library should show. */
export interface LibraryParams {
  channel: string | null;
  tag: string | null;
  /** The home page's search ("" for none; a channel page has its own box). */
  search: string;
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
    search: channel ? "" : (params.get("q") ?? "").trim(),
    legacyFeedTab: params.get("tab") === "feed" && Boolean(channel),
    missing: params.get("missing") === "1",
  };
}

export function withoutTabParam(params: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("tab");
  return next;
}

/**
 * The address with `channel` open (null: none) and no search, or null when it
 * already says so.
 */
export function withChannel(
  params: URLSearchParams,
  channel: string | null
): URLSearchParams | null {
  const current = readLibraryParams(params);
  if (current.channel === channel && !current.search) return null;
  const next = withoutTabParam(params);
  next.delete("q");
  // Opening another channel starts without the tag the old address named.
  next.delete("tag");
  if (channel) next.set("channel", channel);
  else next.delete("channel");
  return next;
}

/** The address with this search ("" for none) in the open tag (null: none). */
export function withSearch(
  params: URLSearchParams,
  search: string,
  tag: string | null
): URLSearchParams {
  const next = new URLSearchParams(params);
  if (tag) next.set("tag", tag);
  else next.delete("tag");
  if (search.trim()) next.set("q", search.trim());
  else next.delete("q");
  return next;
}

/** History state of an address the search box opened or keeps up to date. */
export const FROM_SEARCH_BOX = { fromSearchBox: true };

export function isFromSearchBox(state: unknown): boolean {
  return (
    typeof state === "object" && state !== null && "fromSearchBox" in state
  );
}

/** The sort in force when the user has not picked one (recently). */
export function defaultSortState(
  defaultSort: LibrarySort,
  seed: number
): LibrarySortState {
  return {
    sort: defaultSort,
    order: defaultSort === "title" ? "asc" : "desc",
    randomSeed: defaultSort === "random" ? seed : undefined,
  };
}

/**
 * Picking a sort: titles start at A, size starts largest first, random draws a
 * fresh shuffle. The others keep the direction, except the one titles had.
 */
export function sortAfterChange(
  current: LibrarySortState,
  nextSort: LibrarySort,
  now: number
): LibrarySortState {
  let order = current.order;
  if (nextSort === "title") order = "asc";
  else if (nextSort === "file_size" || current.sort === "title") order = "desc";
  return {
    sort: nextSort,
    order,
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
