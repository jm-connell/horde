import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigationType, useSearchParams } from "react-router-dom";
import { useSearch } from "../../context/SearchContext";
import {
  loadSavedLibrarySort,
  saveLibrarySort,
  type LibrarySort,
  type LibrarySortState,
} from "../../hooks/useLibrarySort";
import type { Settings } from "../../hooks/useSettings";
import {
  buildVideoFilters,
  defaultSortState,
  readLibraryParams,
  sortAfterChange,
  sortAfterToggle,
  withChannel,
  withoutTabParam,
} from "./libraryQuery";

/**
 * The state that decides which videos the library lists: the channel and tag
 * (from the address; a tag is also set by clicks), the Not on disk filter
 * (address only), the sort and the typed search.
 */
export function useLibraryQuery(
  settings: Settings,
  update: (patch: Partial<Settings>) => void
) {
  const [searchParams, setSearchParams] = useSearchParams();
  const { search } = useSearch();
  const navigationType = useNavigationType();
  // The open channel is the address's, so a reload and Back keep it.
  const activeChannel = readLibraryParams(searchParams).channel;
  const setActiveChannel = useCallback(
    (channel: string | null, { replace = false } = {}) => {
      const next = withChannel(searchParams, channel);
      if (next) setSearchParams(next, { replace });
    },
    [searchParams, setSearchParams]
  );
  const [activeTag, setActiveTag] = useState<string | null>(
    searchParams.get("tag")
  );

  // A sort the user picked (recently) wins; otherwise the saved default, which
  // may only arrive after mount (fresh device, or another user just signed in).
  const [chosenSort, setSortState] = useState<LibrarySortState | null>(
    loadSavedLibrarySort
  );
  const [defaultSeed] = useState(() => Date.now());
  const defaultSort = settings.defaultLibrarySort;
  const sortState = useMemo<LibrarySortState>(
    () => chosenSort ?? defaultSortState(defaultSort, defaultSeed),
    [chosenSort, defaultSort, defaultSeed]
  );
  const { sort, order, randomSeed } = sortState;

  useEffect(() => {
    const params = readLibraryParams(searchParams);
    // Replaced, not opened (a renamed channel): the picked tag stays.
    if (navigationType !== "REPLACE") setActiveTag(params.tag);
    if (params.legacyFeedTab) {
      update({ showUndownloadedOnChannel: true });
      setSearchParams(withoutTabParam(searchParams), { replace: true });
    }
  }, [searchParams]); // eslint-disable-line react-hooks/exhaustive-deps -- sync from the URL only; update/setSearchParams are not inputs to this sync

  const [debouncedSearch, setDebouncedSearch] = useState("");
  useEffect(() => {
    const id = setTimeout(() => setDebouncedSearch(search), 300);
    return () => clearTimeout(id);
  }, [search]);

  // Read from the address each render: only a link sets it (after a restore).
  const missingOnly = readLibraryParams(searchParams).missing;
  const clearMissing = () => {
    const next = new URLSearchParams(searchParams);
    next.delete("missing");
    setSearchParams(next);
  };

  const mainFilters = buildVideoFilters({
    search: debouncedSearch,
    channel: activeChannel,
    tag: activeTag,
    missing: missingOnly,
    sort,
    order,
    randomSeed,
  });

  const chooseSort = (next: LibrarySortState) => {
    setSortState(next);
    saveLibrarySort(next);
  };
  const handleSortChange = (nextSort: LibrarySort) =>
    chooseSort(sortAfterChange(sortState, nextSort, Date.now()));
  const toggleOrder = () => chooseSort(sortAfterToggle(sortState, Date.now()));

  return {
    activeChannel,
    setActiveChannel,
    activeTag,
    setActiveTag,
    missingOnly,
    clearMissing,
    sort,
    order,
    debouncedSearch,
    mainFilters,
    handleSortChange,
    toggleOrder,
  };
}
