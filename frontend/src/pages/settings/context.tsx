import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useState,
} from "react";
import type { ReactNode } from "react";
import { useSettings } from "../../hooks/useSettings";
import type {
  BackgroundEffect,
  ChannelSort,
  CustomThemePreset,
  FlowingGradientPreset,
  LibrarySort,
  UiFont,
} from "../../hooks/useSettings";

/**
 * What every tab shares: the search box and the client-side preferences.
 * Anything else a tab needs (server settings, drafts, polling) lives in the
 * hook that tab calls itself.
 */
export type SettingsPageContextValue = {
  // search
  q: string;
  match: (...parts: (string | undefined | null)[]) => boolean;

  // client settings
  settings: ReturnType<typeof useSettings>[0];
  update: ReturnType<typeof useSettings>[1];
  showToast: (msg: string) => void;
  showError: (msg: string) => void;
};

// Re-exported so tabs can pull the same underlying types from one place.
export type {
  BackgroundEffect,
  ChannelSort,
  CustomThemePreset,
  FlowingGradientPreset,
  LibrarySort,
  UiFont,
};

export const SettingsPageContext =
  createContext<SettingsPageContextValue | null>(null);

export function useSettingsPage(): SettingsPageContextValue {
  const ctx = useContext(SettingsPageContext);
  if (!ctx)
    throw new Error("useSettingsPage must be used within SettingsPageContext");
  return ctx;
}

/** Adds a shown section to the count and returns how to take it away. */
const CountSectionContext = createContext<(() => () => void) | null>(null);
const SectionCountContext = createContext(0);

/** Counts what a tab shows, so a search that hides all of it can say so. */
export function useShownSection(shown: boolean): void {
  const count = useContext(CountSectionContext);
  useLayoutEffect(() => (shown && count ? count() : undefined), [shown, count]);
}

/** Stands in for the tab's settings when the search matches none of them. */
export function NoSettingsMatch({ query }: { query: string }) {
  const shown = useContext(SectionCountContext);
  const text = query.trim();
  if (!text) return null;
  const none = shown === 0;
  return (
    <p role="status" className={none ? "text-sm text-muted" : "sr-only"}>
      {none ? `No settings match "${text}".` : ""}
    </p>
  );
}

export function SettingsPageProvider({
  value,
  children,
}: {
  value: SettingsPageContextValue;
  children: ReactNode;
}) {
  const [shown, setShown] = useState(0);
  const count = useCallback(() => {
    setShown((n) => n + 1);
    return () => setShown((n) => n - 1);
  }, []);
  return (
    <SettingsPageContext.Provider value={value}>
      <CountSectionContext.Provider value={count}>
        <SectionCountContext.Provider value={shown}>
          {children}
        </SectionCountContext.Provider>
      </CountSectionContext.Provider>
    </SettingsPageContext.Provider>
  );
}
