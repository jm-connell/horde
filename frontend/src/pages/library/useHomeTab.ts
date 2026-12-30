import { useCallback, useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSettings } from "../../hooks/useSettings";
import { queryKeys } from "../../queries/keys";
import { homeTabOf, takeBrowserHomeTab, type HomeTab } from "../libraryStorage";

/**
 * Library or Recommended on the home page, saved with the account so every
 * visit, on any device, opens on the tab chosen last. A search always shows
 * the library's results, but does not change the saved choice.
 */
export function useHomeTab(searching: boolean) {
  const [settings, update] = useSettings();
  const saved = homeTabOf(settings.homeTab);

  const queryClient = useQueryClient();
  const setHomeTab = useCallback(
    (tab: HomeTab) => {
      // Recommended is as it was left on Back, and asks anew when picked.
      queryClient.removeQueries({ queryKey: queryKeys.discover.left });
      update({ homeTab: tab });
    },
    [queryClient, update]
  );

  // A choice this browser kept before it moved to the account carries over.
  useEffect(() => {
    const old = takeBrowserHomeTab();
    if (old === "recommended") setHomeTab(old);
  }, [setHomeTab]);

  return { homeTab: searching ? "library" : saved, setHomeTab };
}
