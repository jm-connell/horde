import { startTransition, useEffect } from "react";

/** How long typing rests before a list follows it. */
const TYPING_PAUSE_MS = 150;

/**
 * Hands the text of a search box on once typing pauses, so that filtering and
 * drawing a long list never holds up the next letter. An emptied box is handed
 * on at once. `onText` (keep it the same between renders) runs in a transition:
 * a letter typed while the list is being drawn still comes first.
 */
export function useAfterPause(text: string, onText: (text: string) => void) {
  useEffect(() => {
    const handOn = () => startTransition(() => onText(text));
    if (!text) {
      handOn();
      return;
    }
    const timer = window.setTimeout(handOn, TYPING_PAUSE_MS);
    return () => window.clearTimeout(timer);
  }, [text, onText]);
}
