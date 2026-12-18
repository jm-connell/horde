import { useEffect, useState } from "react";

/** How long the chat panel takes to open, close or move (`duration-250`). */
export const CHAT_MOTION_MS = 250;

function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * The value `value` had until it last changed, for `ms` afterwards, else
 * null: the place a panel is leaving, kept on screen while it animates out.
 * Worked out during render, so the leaving panel is never gone for a frame
 * (and keeps its state: it stays where it was in the tree). Under reduced
 * motion, or for a change made `still` (from the keyboard), nothing lingers.
 */
export function useLeaving<T>(
  value: T | null,
  still = false,
  ms = CHAT_MOTION_MS
): T | null {
  const [seen, setSeen] = useState(value);
  const [leaving, setLeaving] = useState<T | null>(null);
  if (seen !== value) {
    setSeen(value);
    setLeaving(seen !== null && !still && !reducedMotion() ? seen : null);
  }
  useEffect(() => {
    if (leaving === null) return;
    const timer = window.setTimeout(() => setLeaving(null), ms);
    return () => window.clearTimeout(timer);
  }, [leaving, ms]);
  return leaving === value ? null : leaving;
}

/** True while `on`, and for `ms` after it turns off (while something closes). */
export function useHeldOn(on: boolean, ms = CHAT_MOTION_MS): boolean {
  return useLeaving(on ? true : null, false, ms) !== null || on;
}
