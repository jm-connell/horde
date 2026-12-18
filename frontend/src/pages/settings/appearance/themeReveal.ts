import type { MouseEvent as ReactMouseEvent } from "react";
import { flushSync } from "react-dom";

/** What a pick was made with: the clicked element, or null for a key press
 *  (Enter or Space on a button fires a click with `detail` 0). */
export function pointerOrigin(e: ReactMouseEvent<Element>): Element | null {
  return e.detail > 0 ? e.currentTarget : null;
}

/**
 * Make a theme change the user just picked with the pointer, revealing the
 * new theme as a circle that grows from the centre of what they clicked over
 * the old one (a view transition; index.css draws it, a short crossfade
 * under reduced motion). `change` saves the pick; it runs inside `flushSync`,
 * so the settings effects paint the theme before the browser takes the new
 * state. Key presses (`from` null) and browsers without view transitions
 * just switch, as do theme changes from anywhere else (load, sync, import).
 */
export function revealTheme(from: Element | null, change: () => void): void {
  if (!from || typeof document.startViewTransition !== "function") {
    change();
    return;
  }
  const box = from.getBoundingClientRect();
  const x = box.left + box.width / 2;
  const y = box.top + box.height / 2;
  const radius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y)
  );
  const root = document.documentElement;
  root.style.setProperty("--theme-reveal-x", `${x}px`);
  root.style.setProperty("--theme-reveal-y", `${y}px`);
  root.style.setProperty("--theme-reveal-r", `${radius}px`);
  // A second pick skips this transition; only the latest one clears the mark.
  const token = String(performance.now());
  root.dataset.themeReveal = token;
  const done = () => {
    if (root.dataset.themeReveal !== token) return;
    delete root.dataset.themeReveal;
    for (const prop of ["x", "y", "r"]) {
      root.style.removeProperty(`--theme-reveal-${prop}`);
    }
  };
  document
    .startViewTransition(() => flushSync(change))
    .finished.then(done, done);
}
