import { useEffect } from "react";

/** Open dialogs that hold the page still; one can open over another. */
let holding = 0;

/**
 * Keep the page from scrolling under a dialog. On <html>, which is what scrolls:
 * hiding <body>'s overflow instead cuts the page to the height of the window, and
 * closing the dialog leaves it at the top.
 */
export function useScrollLock(active = true): void {
  useEffect(() => {
    if (!active) return;
    const { style } = document.documentElement;
    holding += 1;
    style.overflow = "hidden";
    return () => {
      holding -= 1;
      if (holding === 0) style.overflow = "";
    };
  }, [active]);
}
