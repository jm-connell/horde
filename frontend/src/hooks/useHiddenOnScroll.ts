import { useCallback, useEffect, useRef, useState } from "react";

/** How long the page keeps moving by itself after the screen was turned. */
const TURN_MS = 400;

/**
 * Whether a bar gives its room to the page: hidden while scrolling down, back
 * on scrolling up, at the top, and when the screen is turned. `hold` keeps it
 * in place (a menu is open).
 */
export function useHiddenOnScroll(
  active: boolean,
  hold = false
): [hidden: boolean, show: () => void] {
  const [hidden, setHidden] = useState(false);
  const lastY = useRef(0);
  const show = useCallback(() => setHidden(false), []);

  useEffect(() => {
    if (!active) {
      setHidden(false);
      return;
    }
    let turning = 0;
    lastY.current = window.scrollY;
    const onScroll = () => {
      const y = window.scrollY;
      const delta = y - lastY.current;
      lastY.current = y;
      if (hold || turning || y < 8) setHidden(false);
      else if (delta > 4) setHidden(true);
      else if (delta < -4) setHidden(false);
    };
    // Turned back upright, a page can be too short to scroll: scrolling up
    // would never bring the bar back.
    const onTurn = () => {
      setHidden(false);
      window.clearTimeout(turning);
      turning = window.setTimeout(() => {
        turning = 0;
        // iOS can keep the old scroll offset, past the end of the shorter
        // page: taps then miss the fixed bars. Asking for the offset the page
        // does have puts that right.
        const end = document.documentElement.scrollHeight - window.innerHeight;
        window.scrollTo(0, Math.max(0, Math.min(window.scrollY, end)));
        lastY.current = window.scrollY;
      }, TURN_MS);
    };
    const upright = window.matchMedia("(orientation: portrait)");
    window.addEventListener("scroll", onScroll, { passive: true });
    upright.addEventListener("change", onTurn);
    return () => {
      window.clearTimeout(turning);
      window.removeEventListener("scroll", onScroll);
      upright.removeEventListener("change", onTurn);
    };
  }, [active, hold]);

  return [hidden, show];
}
