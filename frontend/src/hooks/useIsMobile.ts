import { useEffect, useState } from "react";
import { useMediaQuery } from "./useMediaQuery";

const QUERY =
  "(max-width: 768px), (orientation: landscape) and (max-height: 500px)";

// True on narrow viewports and short landscape phones. Used to swap in
// touch-friendly player controls and layouts.
export function useIsMobile(): boolean {
  const [isMobile, setIsMobile] = useState(
    () => typeof window !== "undefined" && window.matchMedia(QUERY).matches
  );

  useEffect(() => {
    const mql = window.matchMedia(QUERY);
    const onChange = () => setIsMobile(mql.matches);
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);

  return isMobile;
}

/**
 * A phone in the hand: the small layout, and no mouse. A small window on a
 * computer (or a page at 200% zoom) has the small layout alone, and keeps what
 * a mouse and a keyboard work with.
 */
export function useTouchPhone(): boolean {
  const isMobile = useIsMobile();
  const mouse = useMediaQuery("(hover: hover) and (pointer: fine)");
  return isMobile && !mouse;
}
