import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  NavLink,
  useLocation,
  useNavigate,
  useNavigationType,
} from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../context/AuthContext";
import { useDownloads } from "../context/DownloadContext";
import {
  usePlaybackLayout,
  usePlaybackSession,
} from "../context/PlaybackContext";
import { useSearch } from "../context/SearchContext";
import { useHomeReset } from "../context/HomeResetContext";
import { useBackToClose } from "../hooks/useBackToClose";
import { useHiddenOnScroll } from "../hooks/useHiddenOnScroll";
import { useInstalledApp } from "../hooks/useInstalledApp";
import { useIsMobile } from "../hooks/useIsMobile";
import { useMenuKeyboard } from "../hooks/useMenuKeyboard";
import { useVisualViewport } from "../hooks/useVisualViewport";
import { loadSettings, useSettings } from "../hooks/useSettings";
import { FROM_SEARCH_BOX, withSearch } from "../pages/library/libraryQuery";
import { addSearch, removeSearch } from "../searchHistory";
import AccountMenu from "./auth/AccountMenu";
import { AnimatedCircularProgressBar } from "./AnimatedCircularProgressBar";
import { queryKeys } from "../queries/keys";
import { useReviewCount } from "../queries/status";
import Collapse from "./Collapse";
import ConnectionTag from "./ConnectionTag";
import { DownloadIcon, ProgressRing } from "./downloadIcons";
import {
  itemProgress,
  useConnectivity,
  useOfflineDownloads,
} from "../offline/hooks";
import LiquidGlass from "./LiquidGlass";
import LiquidNav from "./LiquidNav";
import NavAskButton from "./NavAskButton";
import { isLinkActive, useNavLinks } from "./navLinks";
import NavSearchField from "./NavSearchField";
import RollingNumber from "./RollingNumber";
import { actionForKey, resolveHotkeys } from "../hotkeys";
import {
  isInteractiveControl,
  isTextEntryTarget,
  ownsArrowKeys,
} from "../utils/keyboardTarget";

/** Ask, search box and account button before the desktop layout has been measured. */
const DESKTOP_RIGHT_ESTIMATE_PX = 380;

const ICON_BTN =
  "ui-nav-icon relative z-10 shrink-0 bg-transparent p-1.5 text-gray-300 hover:text-gray-100";

export default function TopNav() {
  const queryClient = useQueryClient();
  const { can, user } = useAuth();
  // Import lists every channel's files: not for an account limited to some.
  const mayImport = can("download") && user?.allowed_channels == null;
  const reviewCount = useReviewCount({ interval: 30_000, enabled: mayImport });
  const importCount = (mayImport && reviewCount.data) || 0;
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuRendered, setMenuRendered] = useState(false);
  const [menuShown, setMenuShown] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [useHamburger, setUseHamburger] = useState(false);
  /** The bar has room to be as narrow as the picture in theater. */
  const [insetFits, setInsetFits] = useState(false);
  const [navHidden, showNav] = useHiddenOnScroll(
    useHamburger,
    menuOpen || searchOpen || menuRendered
  );
  // The bar's height below the safe-area inset. The inset itself is added in
  // CSS (`navOffset`): iOS changes it after load (launch, rotation, leaving
  // fullscreen) without resizing the header's content box, so a measured
  // total went stale and left a gap or put the nav over the page.
  const [barH, setBarH] = useState(56);
  const { activeCount, runningPercent } = useDownloads();
  const { search, setSearch, commitSearch } = useSearch();
  const { resetHome } = useHomeReset();
  const [settings, updateSettings] = useSettings();
  const location = useLocation();
  const navigate = useNavigate();
  const { mode } = usePlaybackSession();
  const { videoFrameInset } = usePlaybackLayout();
  const isMobile = useIsMobile();
  const installed = useInstalledApp();
  // Typing in the search box: iOS pans the page for the keyboard and would
  // take the fixed nav (and the box) off screen with it.
  const viewport = useVisualViewport(useHamburger && searchOpen);
  const net = useConnectivity();
  const offlineMode = net.status === "offline";
  const offlineSnap = useOfflineDownloads();
  // Private downloads of other accounts still earn the link: the page says
  // how to get at them.
  const hasOfflineItems =
    offlineSnap.items.length > 0 ||
    offlineSnap.hidden.some((group) => group.count > 0);
  const activeOffline = offlineSnap.items.find(
    (i) => i.status === "downloading" || i.status === "queued"
  );
  const activeOfflineProgress = itemProgress(
    activeOffline,
    offlineSnap.liveBytes
  ).progress;
  // The menu (phones, narrow windows) lists every page; the bar on a wider
  // screen shows the ones this account chose, in its order. The bar gives
  // way to the menu where every page would not fit (measured below), so a
  // short bar never leaves a phone without a way to the rest.
  const NAV_LINKS = useNavLinks();
  const BAR_LINKS = useNavLinks(settings.navBarItems);
  // Matches Watch.tsx's `isWide` so the nav breaks out full-bleed with the player.
  const isTheaterWide =
    !isMobile && mode === "theater" && location.pathname.startsWith("/watch");
  const indicatorOn = settings.navIndicator !== "none";
  const measureRef = useRef<HTMLDivElement>(null);
  const headerRef = useRef<HTMLElement>(null);
  const headerRowRef = useRef<HTMLDivElement>(null);
  const brandRef = useRef<HTMLAnchorElement>(null);
  const tagRef = useRef<HTMLDivElement>(null);
  /** Width of the desktop right side, last time it was laid out. */
  const desktopRightW = useRef<number | null>(null);
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const menuPanelRef = useRef<HTMLElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const desktopSearchRef = useRef<HTMLInputElement>(null);

  const navOffset = `calc(env(safe-area-inset-top) + ${barH}px)`;

  const showDownloadBadge = settings.showDownloadNavBadge && activeCount > 0;
  const showDownloadRing = showDownloadBadge && runningPercent !== null;

  // Refresh the badge when navigating to the import page (e.g. after the
  // scanner ingested files).
  const onImportPage =
    location.pathname === "/import" || location.pathname === "/review";
  useEffect(() => {
    if (onImportPage)
      void queryClient.invalidateQueries({ queryKey: queryKeys.review.count });
  }, [onImportPage, queryClient]);

  useEffect(() => {
    setMenuOpen(false);
    if (location.pathname !== "/") setSearchOpen(false);
  }, [location.pathname]);

  // A search in the address (after a reload, or Back to the results) shows its
  // words. Nobody tapped the box, so it does not take the focus: on a phone that
  // would raise the keyboard over the results.
  const searchedFor =
    location.pathname === "/"
      ? new URLSearchParams(location.search).get("q")
      : null;
  const typing = useRef(false);
  const navigationType = useNavigationType();
  const lastSearchedFor = useRef(searchedFor);
  useEffect(() => {
    const left = lastSearchedFor.current;
    lastSearchedFor.current = searchedFor;
    if (searchedFor) setSearchOpen(true);
    // Back out of the results, or on to a tab: the box goes with them. (Emptied
    // by hand, which replaces the address, it stays.)
    else if (navigationType === "POP" || (left && navigationType === "PUSH"))
      setSearchOpen(false);
  }, [searchedFor, navigationType]);

  useEffect(() => {
    if (!useHamburger) {
      setMenuRendered(false);
      setMenuShown(false);
      return;
    }
    if (menuOpen) {
      setMenuRendered(true);
      const id = requestAnimationFrame(() => {
        requestAnimationFrame(() => setMenuShown(true));
      });
      return () => cancelAnimationFrame(id);
    }
    setMenuShown(false);
    const t = window.setTimeout(() => setMenuRendered(false), 320);
    return () => window.clearTimeout(t);
  }, [menuOpen, useHamburger]);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    const onPointer = (e: PointerEvent) => {
      const t = e.target as Node;
      if (headerRef.current?.contains(t) || menuPanelRef.current?.contains(t)) {
        return;
      }
      setMenuOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onPointer);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onPointer);
    };
  }, [menuOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSearchOpen(false);
    };
    window.addEventListener("keydown", onKey);
    const id = window.setTimeout(() => {
      if (typing.current) searchInputRef.current?.focus();
      typing.current = false;
    }, 0);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.clearTimeout(id);
    };
  }, [searchOpen]);

  // Overflow check is authoritative — force hamburger whenever nav won't fit.
  useLayoutEffect(() => {
    const check = () => {
      const measure = measureRef.current;
      const row = headerRowRef.current;
      if (!measure || !row) return;
      const brandW = brandRef.current?.offsetWidth ?? 110;
      // Judge "fits" against the desktop right side (connection tag, search
      // box, account) in both modes. In hamburger mode that side is not
      // rendered; measuring what is there instead made the two modes disagree
      // and flip back and forth across a band of window widths.
      const right = tagRef.current;
      if (right?.dataset.navRight === "desktop") {
        desktopRightW.current = right.offsetWidth;
      }
      const rightW =
        desktopRightW.current ??
        (right?.offsetWidth ?? 0) + DESKTOP_RIGHT_ESTIMATE_PX;
      const gap = 16;
      const menuW = 48;
      const available = row.clientWidth - brandW - rightW - menuW - gap * 3;
      const spare = available - 4 - measure.scrollWidth;
      setUseHamburger(spare < 0);
      // The menu's bar is short enough; the links' one has what is spare. The
      // usual gutter (24px a side) is counted in that already.
      setInsetFits(spare < 0 || 2 * (videoFrameInset - 24) <= spare);
    };
    check();
    const ro = new ResizeObserver(check);
    if (headerRowRef.current) ro.observe(headerRowRef.current);
    if (measureRef.current) ro.observe(measureRef.current);
    window.addEventListener("resize", check);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", check);
    };
  }, [
    settings.fontSize,
    settings.textSize,
    importCount,
    showDownloadBadge,
    showDownloadRing,
    activeCount,
    net.status,
    net.offerOffline,
    NAV_LINKS.length,
    videoFrameInset,
  ]);

  useLayoutEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const measure = () =>
      setBarH(
        Math.max(
          0,
          el.offsetHeight - parseFloat(getComputedStyle(el).paddingTop)
        )
      );
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [
    useHamburger,
    searchOpen,
    menuOpen,
    settings.fontSize,
    settings.textSize,
  ]);

  const openSearch = () => {
    typing.current = true;
    // Render the box and focus it within the tap: iOS only raises the
    // keyboard for a focus made while handling the user's gesture.
    flushSync(() => {
      setMenuOpen(false);
      showNav();
      setSearchOpen(true);
    });
    (useHamburger ? searchInputRef : desktopSearchRef).current?.focus();
    // To the home page, without a channel or tag but with any search.
    const query = withSearch(new URLSearchParams(), search, null).toString();
    if (
      location.pathname !== "/" ||
      new URLSearchParams(location.search).toString() !== query
    ) {
      navigate({ pathname: "/", search: query }, { state: FROM_SEARCH_BOX });
    }
  };

  // The installed app's tab bar has a Search tab (BottomTabBar). No
  // dependency list: openSearch reads the current location.
  useEffect(() => {
    window.addEventListener("horde:open-search", openSearch);
    return () => window.removeEventListener("horde:open-search", openSearch);
  });

  // Search lives in the nav on every page; results are the home page's, so
  // typing anywhere else, or on a `?channel=` page, goes home. Library puts
  // what is typed in the address (`/?q=`) and keeps a tag filter on home.
  // New results start at the top, however far down the page was scrolled.
  const onSearchInput = (value: string) => {
    setSearch(value);
    const onHome =
      location.pathname === "/" &&
      !new URLSearchParams(location.search).has("channel");
    if (!onHome) navigate("/", { state: FROM_SEARCH_BOX });
    window.scrollTo({ top: 0 });
  };

  // Recent searches (the account's, synced): a search counts once it is
  // run (Enter or a pick) or a result is opened, not at each key typed.
  const recordSearch = (query: string) =>
    updateSettings({
      searchHistory: addSearch(loadSettings().searchHistory, query),
    });

  const onSearchEnter = () => {
    commitSearch();
    recordSearch(search);
    window.scrollTo({ top: 0 });
  };

  const onSearchPick = (query: string) => {
    onSearchInput(query);
    commitSearch();
    recordSearch(query);
    // The results, not the keyboard (which covers them on a phone).
    (useHamburger ? searchInputRef : desktopSearchRef).current?.blur();
  };

  const onSearchRemove = (query: string) =>
    updateSettings({
      searchHistory: removeSearch(loadSettings().searchHistory, query),
    });

  // A result opened from the home page's search keeps that search (not Back
  // to a video, which leaves a half-typed search in the box).
  const lastPathname = useRef(location.pathname);
  useEffect(() => {
    const from = lastPathname.current;
    lastPathname.current = location.pathname;
    if (
      navigationType !== "POP" &&
      from === "/" &&
      location.pathname.startsWith("/watch") &&
      search.trim()
    )
      recordSearch(search);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs on navigation only; the search is read as it stands then
  }, [location.pathname]);

  // The "Focus search" hotkey, on every page. No dependency list: it reads
  // the current layout and settings each render.
  useEffect(() => {
    const hotkeys = resolveHotkeys(settings.hotkeys);
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTextEntryTarget(e.target)) return;
      if (e.key.length === 1 && !settings.playerShortcuts) return;
      if (e.key === " " && isInteractiveControl(e.target)) return;
      if (e.key.startsWith("Arrow") && ownsArrowKeys(e.target)) return;
      if (actionForKey(hotkeys, e.key) !== "focusSearch") return;
      e.preventDefault();
      if (useHamburger) {
        // Open the box where we are; typing goes home (onSearchInput), so a
        // stray key press does not pull the user off the watch page.
        setMenuOpen(false);
        showNav();
        typing.current = true;
        setSearchOpen(true);
      } else {
        desktopSearchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const closeSearch = () => {
    setSearchOpen(false);
    searchInputRef.current?.blur();
  };

  // The logo and Home do more than link to `/`: they put the home page back
  // the way a fresh load would, dropping any channel, tag or search results.
  // The Library/Recommended choice is saved, so it is kept. A modified click
  // opens a new tab and leaves this one alone.
  const onHomeClick = (e: React.MouseEvent) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
      return;
    setMenuOpen(false);
    setSearchOpen(false);
    resetHome();
  };

  useBackToClose(menuOpen && useHamburger, () => setMenuOpen(false));
  // Tab past its last link closes it: the page under it cannot be seen.
  useMenuKeyboard(menuPanelRef, menuOpen && menuShown, {
    kind: "popup",
    label: "Navigation",
    onClose: () => setMenuOpen(false),
    triggerRef: menuBtnRef,
  });
  // With results under it, or on their way, Back leaves both.
  useBackToClose(
    searchOpen && useHamburger && !searchedFor && !search.trim(),
    closeSearch
  );

  const toggleMenu = () => {
    setSearchOpen(false);
    showNav();
    setMenuOpen((v) => !v);
  };

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `ui-interactive relative z-10 px-4 py-2 rounded-lg text-sm font-medium transition-colors duration-200 whitespace-nowrap ${
      isActive
        ? indicatorOn
          ? "text-accent"
          : "bg-accent/15 text-accent"
        : "text-gray-400 hover:text-gray-100"
    } ${!indicatorOn && !isActive ? "hover:bg-ink-800" : ""}`;

  const mobileLinkClass = ({ isActive }: { isActive: boolean }) =>
    `ui-interactive relative z-10 block px-4 py-3 rounded-lg text-sm font-medium transition-colors duration-200 ${
      isActive
        ? indicatorOn
          ? "text-accent"
          : "bg-accent/15 text-accent"
        : "text-gray-300 hover:text-gray-100"
    } ${!indicatorOn && !isActive ? "hover:bg-ink-800" : ""}`;

  const badge = (count: number) =>
    count > 0 ? (
      <span className="rounded-full bg-accent px-2 py-0.5 text-xs font-bold text-on-accent">
        <RollingNumber value={count} />
      </span>
    ) : null;

  const importBadge = badge(importCount);
  // While downloads run, the count sits inside a ring of their progress:
  // one badge, not two.
  const downloadBadge = showDownloadRing ? (
    <AnimatedCircularProgressBar
      value={runningPercent ?? 0}
      strokeWidth={9}
      className="relative -my-0.5 h-6 w-6 shrink-0"
    >
      <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 text-[10px] font-bold leading-none text-on-accent">
        <RollingNumber value={activeCount} />
      </span>
    </AnimatedCircularProgressBar>
  ) : (
    badge(showDownloadBadge ? activeCount : 0)
  );

  const mobileBadgeCount = importCount + (showDownloadBadge ? activeCount : 0);

  const linkBadge = (label: string) =>
    label === "Import"
      ? importBadge
      : label === "Download"
        ? downloadBadge
        : null;

  const desktopLinks = BAR_LINKS.map((link) => {
    const active = isLinkActive(location.pathname, link.to, link.end);
    return (
      <NavLink
        key={link.to}
        to={link.to}
        end={link.end}
        onClick={link.to === "/" ? onHomeClick : undefined}
        className={linkClass}
        data-liquid-active={active ? "true" : undefined}
      >
        <span className="flex items-center gap-2">
          {link.label}
          {linkBadge(link.label)}
        </span>
      </NavLink>
    );
  });

  return (
    <>
      <header
        ref={headerRef}
        data-horde="nav"
        data-nav-hidden={navHidden ? "true" : undefined}
        style={viewport?.keyboard ? { top: viewport.top } : undefined}
        className={`ui-panel ui-glass-host fixed inset-x-0 top-0 z-30 border-b border-ink-700 bg-ink-950/90 pt-[env(safe-area-inset-top)] backdrop-blur-sm motion-reduce:transition-none ${
          settings.translucentPanelLegibility ? "ui-panel-legible" : ""
        } ${
          useHamburger ? "transition-transform duration-200 ease-out" : ""
        } ${navHidden ? "pointer-events-none -translate-y-full" : "translate-y-0"}`}
      >
        <LiquidGlass legible edges={["bottom"]} />
        <div
          ref={headerRowRef}
          className={`@container relative z-50 mx-auto flex items-center gap-2 py-1.5 transition-[max-width] duration-300 ease-out md:py-3 ${
            isTheaterWide ? "max-w-none" : "max-w-[1920px] px-3 md:px-6"
          }`}
          style={
            isTheaterWide
              ? {
                  // Align with the letterboxed video frame if the bar fits
                  // in its width, but never closer to the edge than the
                  // normal md:px-6 gutter (a video that fills the width has a
                  // 0 inset).
                  paddingInline: `max(${insetFits ? videoFrameInset : 0}px, 1.5rem)`,
                }
              : undefined
          }
        >
          <NavLink
            ref={brandRef}
            to="/"
            onClick={onHomeClick}
            // On a small phone, or one with a large interface, the open search
            // box needs its room.
            className={`ui-interactive mr-2 flex shrink-0 items-center gap-2 rounded-lg px-1.5 py-0.5 sm:mr-4 sm:px-2 sm:py-1 ${
              useHamburger && searchOpen ? "@max-[20.5rem]:hidden" : ""
            }`}
          >
            <span className="text-xl font-bold tracking-tight text-accent">
              HORDE
            </span>
          </NavLink>

          {useHamburger && (
            <div ref={tagRef} className="flex shrink-0 empty:hidden">
              <ConnectionTag />
            </div>
          )}

          <div
            ref={measureRef}
            className="pointer-events-none invisible absolute left-0 top-0 -z-10 flex w-max items-center gap-1"
            aria-hidden
          >
            {NAV_LINKS.map((link) => (
              <span
                key={link.to}
                className="flex items-center gap-2 px-4 py-2 text-sm font-medium whitespace-nowrap"
              >
                {link.label}
                {linkBadge(link.label)}
              </span>
            ))}
          </div>

          {!useHamburger && (
            <LiquidNav
              className="flex min-w-0 items-center gap-1"
              dependency={location.pathname}
            >
              {desktopLinks}
            </LiquidNav>
          )}

          {/* Desktop: pill sits at the far right so it never shifts the links. */}
          {!useHamburger && (
            <div
              ref={tagRef}
              data-nav-right="desktop"
              className="ml-auto flex shrink-0 pl-4 empty:hidden"
            >
              {/* Spacing lives on a wrapper that collapses while online. */}
              <div className="mr-3 flex empty:hidden">
                <ConnectionTag popupAlign="end" />
              </div>
              <NavAskButton compact={false} />
              <NavSearchField
                inputRef={desktopSearchRef}
                dataHorde="nav-search"
                className="relative mr-2 w-32 self-center xl:w-48"
                value={search}
                history={settings.searchHistory}
                onInput={onSearchInput}
                onSubmit={onSearchEnter}
                onPick={onSearchPick}
                onRemove={onSearchRemove}
                onEscape={(input) => input.blur()}
              />
              <AccountMenu variant="dropdown" />
            </div>
          )}

          {useHamburger && (
            <div
              className={`ml-auto flex min-w-0 items-center gap-0.5 ${
                searchOpen ? "flex-1" : "shrink-0"
              }`}
            >
              {searchOpen && (
                <NavSearchField
                  inputRef={searchInputRef}
                  className="relative mr-1 min-w-0 flex-1"
                  value={search}
                  history={settings.searchHistory}
                  onInput={onSearchInput}
                  onSubmit={onSearchEnter}
                  onPick={onSearchPick}
                  onRemove={onSearchRemove}
                />
              )}
              {!searchOpen && (hasOfflineItems || offlineMode) && (
                <NavLink
                  to="/offline"
                  className={ICON_BTN}
                  aria-label={
                    activeOffline
                      ? `Offline downloads (${Math.round(activeOfflineProgress * 100)}%)`
                      : "Offline downloads"
                  }
                  data-horde="nav-offline"
                >
                  {activeOffline ? (
                    <ProgressRing
                      progress={activeOfflineProgress}
                      className="h-5 w-5 text-accent"
                    />
                  ) : (
                    <DownloadIcon className="h-5 w-5" />
                  )}
                </NavLink>
              )}
              {/* The installed app's tab bar has its own Ask tab. */}
              {!searchOpen && !(installed && isMobile) && (
                <NavAskButton compact className={ICON_BTN} />
              )}
              <button
                type="button"
                onClick={() => (searchOpen ? closeSearch() : openSearch())}
                className={ICON_BTN}
                aria-label={searchOpen ? "Close search" : "Search"}
                aria-expanded={searchOpen}
              >
                {searchOpen ? (
                  <svg
                    viewBox="0 0 24 24"
                    className="h-5 w-5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.25"
                    strokeLinecap="round"
                    aria-hidden
                  >
                    <path d="M6 6l12 12M18 6 6 18" />
                  </svg>
                ) : (
                  <svg
                    viewBox="0 0 24 24"
                    className="h-5 w-5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.25"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden
                  >
                    <circle cx="11" cy="11" r="7" />
                    <path d="m20 20-3.5-3.5" />
                  </svg>
                )}
              </button>
              <button
                ref={menuBtnRef}
                type="button"
                onClick={toggleMenu}
                className={ICON_BTN}
                aria-label="Toggle navigation menu"
                aria-expanded={menuOpen}
              >
                <span className="flex items-center gap-2">
                  {badge(mobileBadgeCount)}
                  {menuOpen ? (
                    <svg
                      viewBox="0 0 24 24"
                      className="h-6 w-6"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2.25"
                      strokeLinecap="round"
                      aria-hidden
                    >
                      <path d="M6 6l12 12M18 6 6 18" />
                    </svg>
                  ) : (
                    <svg
                      viewBox="0 0 24 24"
                      className="h-6 w-6"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2.25"
                      strokeLinecap="round"
                      aria-hidden
                    >
                      <path d="M4 7h16M4 12h16M4 17h16" />
                    </svg>
                  )}
                </span>
              </button>
            </div>
          )}
        </div>
      </header>
      {useHamburger && menuRendered && (
        <>
          <button
            type="button"
            tabIndex={-1}
            aria-label="Close navigation menu"
            className={`fixed inset-0 z-20 cursor-default bg-black/40 transition-opacity duration-300 ease-fluid motion-reduce:transition-none ${
              menuShown ? "opacity-100" : "pointer-events-none opacity-0"
            }`}
            onClick={() => setMenuOpen(false)}
          />
          <nav
            ref={menuPanelRef}
            className="fixed inset-x-0 z-40"
            style={{ top: navOffset }}
          >
            <Collapse
              open={menuShown}
              className="ui-glass-collapse motion-reduce:transition-none"
            >
              <div
                data-horde="nav-menu"
                className={`ui-panel ui-glass-host ui-glass-fade relative border-b border-ink-700 bg-ink-950 shadow-2xl ${
                  settings.translucentPanelLegibility ? "ui-panel-legible" : ""
                }`}
              >
                <LiquidGlass legible edges={["bottom"]} />
                <div
                  className="relative overflow-y-auto overscroll-contain"
                  style={{ maxHeight: `calc(100dvh - ${navOffset})` }}
                >
                  <LiquidNav
                    className="mx-auto flex max-w-[1920px] flex-col gap-1 px-3 py-3 md:px-6"
                    dependency={location.pathname}
                  >
                    {NAV_LINKS.map((link) => {
                      const active = isLinkActive(
                        location.pathname,
                        link.to,
                        link.end
                      );
                      return (
                        <NavLink
                          key={link.to}
                          to={link.to}
                          end={link.end}
                          onClick={link.to === "/" ? onHomeClick : undefined}
                          className={mobileLinkClass}
                          data-liquid-active={active ? "true" : undefined}
                        >
                          <span className="flex items-center gap-2">
                            {link.label}
                            {linkBadge(link.label)}
                          </span>
                        </NavLink>
                      );
                    })}
                  </LiquidNav>
                  <AccountMenu
                    variant="list"
                    onNavigate={() => setMenuOpen(false)}
                  />
                </div>
              </div>
            </Collapse>
          </nav>
        </>
      )}
      <div aria-hidden className="shrink-0" style={{ height: navOffset }} />
    </>
  );
}
