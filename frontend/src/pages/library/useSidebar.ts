import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Settings } from "../../hooks/useSettings";
import { EASE_FLUID } from "../../motion";

const NARROW_BELOW_PX = 1100;
/** Tailwind's `md`: neither the rail nor its overlay shows on a phone. */
const SHOWN_FROM_PX = 768;

/** The open rail (`w-56`) and its gap (`gap-6`): what folding it moves the page by. */
const RAIL_REM = 14 + 1.5;

/**
 * The channel rail: folded or open on wide screens, an overlay on narrow ones.
 * Folded, its arrow is in the page's header row (`expandRef`); open, in the
 * rail or the overlay (`collapseRef`).
 */
export function useSidebar(
  settings: Settings,
  update: (patch: Partial<Settings>) => void
) {
  const [narrowViewport, setNarrowViewport] = useState(
    () => typeof window !== "undefined" && window.innerWidth < NARROW_BELOW_PX
  );
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth : 0
  );
  const [sidebarOverlayOpen, setSidebarOverlayOpen] = useState(false);
  const [sidebarOverlayVisible, setSidebarOverlayVisible] = useState(false);

  useEffect(() => {
    const onResize = () => {
      const width = window.innerWidth;
      const narrow = width < NARROW_BELOW_PX;
      setViewportWidth(width);
      setNarrowViewport(narrow);
      if (!narrow || width < SHOWN_FROM_PX) {
        setSidebarOverlayOpen(false);
        setSidebarOverlayVisible(false);
      }
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const expandRef = useRef<HTMLButtonElement>(null);
  const collapseRef = useRef<HTMLButtonElement>(null);
  const toggled = useRef(false);
  const open = narrowViewport ? sidebarOverlayOpen : !settings.sidebarCollapsed;

  // One arrow goes as the other comes: the focus moves along, and the header's
  // stays where the eye is while the page slides in under it from the right.
  useLayoutEffect(() => {
    if (!toggled.current) return;
    toggled.current = false;
    const arrow = (open ? collapseRef : expandRef).current;
    arrow?.focus({ preventScroll: true });
    if (
      open ||
      narrowViewport ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      return;
    arrow?.animate([{ translate: `-${RAIL_REM}rem` }, { translate: "0" }], {
      duration: 300,
      easing: EASE_FLUID,
    });
  }, [open, narrowViewport]);

  const openSidebar = () => {
    toggled.current = true;
    if (narrowViewport) {
      setSidebarOverlayVisible(true);
      // Next frame so the enter transition runs from the closed state.
      requestAnimationFrame(() => {
        requestAnimationFrame(() => setSidebarOverlayOpen(true));
      });
    } else {
      update({ sidebarCollapsed: false });
    }
  };

  const closeSidebar = () => {
    toggled.current = open;
    if (narrowViewport) setSidebarOverlayOpen(false);
    else update({ sidebarCollapsed: true });
  };

  // Unmount overlay after exit transition completes.
  useEffect(() => {
    if (sidebarOverlayOpen) {
      setSidebarOverlayVisible(true);
      return;
    }
    if (!sidebarOverlayVisible) return;
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setSidebarOverlayVisible(false);
      return;
    }
    const t = window.setTimeout(() => setSidebarOverlayVisible(false), 320);
    return () => window.clearTimeout(t);
  }, [sidebarOverlayOpen, sidebarOverlayVisible]);

  useEffect(() => {
    if (!narrowViewport) {
      setSidebarOverlayOpen(false);
      setSidebarOverlayVisible(false);
    }
  }, [narrowViewport]);

  return {
    // Always collapsed on a narrow screen, which says nothing about how the
    // person wants it on a wide one.
    sidebarCollapsed: narrowViewport || settings.sidebarCollapsed,
    narrowViewport,
    viewportWidth,
    sidebarOverlayOpen,
    sidebarOverlayVisible,
    openSidebar,
    closeSidebar,
    expandRef,
    collapseRef,
  };
}
