import type { ReactNode } from "react";
import type { HomeTab } from "../libraryStorage";
import type { Settings } from "../../hooks/useSettings";
import SourceLegend from "../../components/discover/SourceLegend";
import { CloseIcon } from "../../components/icons";
import HomeTabs from "./HomeTabs";

/**
 * The row above the home and tag lists: title, home tabs (with the
 * Recommended outline legend beside them from `md`; on phones it is in the
 * Algorithm panel) and `children` for the page's search and sort controls,
 * or Recommended's actions. Channel pages have their own header
 * (ChannelHeader).
 */
export default function LibraryHeader({
  leading,
  headline,
  isHome,
  showHomeTabs,
  homeTab,
  onHomeTab,
  missingOnly,
  onClearMissing,
  settings,
  children,
}: {
  /** Before the title: the folded channel list's arrow. */
  leading?: ReactNode;
  headline: string;
  isHome: boolean;
  showHomeTabs: boolean;
  homeTab: HomeTab;
  onHomeTab: (tab: HomeTab) => void;
  /** The list shows only videos whose file is not on disk (`?missing=1`). */
  missingOnly: boolean;
  onClearMissing: () => void;
  settings: Settings;
  children: ReactNode;
}) {
  // Recommended has no controls on this row (Algorithm and Refresh sit with
  // its category chips), so on phones the slot takes no row of its own as
  // the library's sort controls do.
  const onRecommended = showHomeTabs && homeTab === "recommended";
  return (
    <div
      className={`mb-5 flex min-w-0 items-center gap-x-2 gap-y-3 sm:gap-x-3 ${
        isHome ? "max-md:flex-wrap md:flex-nowrap" : "flex-wrap"
      }`}
    >
      {/* The arrow never stands alone on a line: a long tag is cut instead. */}
      <div
        className={
          isHome ? "contents" : "flex max-w-full min-w-0 items-center gap-3"
        }
      >
        {leading}
        <h1
          className={`${
            isHome
              ? "sr-only shrink-0 lg:not-sr-only lg:flex"
              : "min-w-0 truncate"
          } text-2xl font-bold text-gray-100`}
        >
          {headline}
        </h1>
      </div>

      {missingOnly && (
        <button
          type="button"
          onClick={onClearMissing}
          aria-label="Clear filter: Not on disk"
          className="inline-flex shrink-0 items-center gap-1 rounded-full bg-accent px-3 py-1 text-xs font-medium text-on-accent"
        >
          Not on disk <CloseIcon />
        </button>
      )}

      {showHomeTabs && (
        <HomeTabs
          homeTab={homeTab}
          navIndicator={settings.navIndicator}
          onSelect={onHomeTab}
        />
      )}
      {onRecommended && settings.showRecommendedSources && (
        <SourceLegend className="max-md:hidden" />
      )}

      <div
        data-header-filters
        className={`ml-auto flex min-w-0 items-center justify-end gap-1.5 sm:gap-2 md:w-auto md:flex-1 md:basis-auto ${
          onRecommended ? "flex-1" : "w-full basis-full"
        }`}
      >
        {children}
      </div>
    </div>
  );
}
