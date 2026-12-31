import { createContext, useContext, useLayoutEffect, useRef } from "react";
import type { BackStack, CloseLayer } from "../backStack";

/** Set in main.tsx, around the router that shares its history. */
export const BackStackContext = createContext<BackStack | null>(null);

/**
 * While `active`, Back closes this layer (dialog, sheet, panel) instead of
 * leaving the page; the one opened last goes first. `onBack` returns `false`
 * when it cannot close now. A new `layer` (another tab of a panel) counts as
 * another layer.
 */
export function useBackToClose(
  active: boolean,
  onBack: CloseLayer,
  layer?: string
): void {
  const stack = useContext(BackStackContext);
  const onBackRef = useRef(onBack);
  onBackRef.current = onBack;
  // A layout effect: Back works from the moment the layer shows.
  useLayoutEffect(() => {
    if (!active || !stack) return;
    return stack.add(() => onBackRef.current());
  }, [active, layer, stack]);
}
