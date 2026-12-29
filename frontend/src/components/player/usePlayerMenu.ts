import { useCallback, useState, type RefObject } from "react";
import { useBackToClose } from "../../hooks/useBackToClose";
import { useIsMobile } from "../../hooks/useIsMobile";

export type PlayerMenu = "speed" | "quality";

/** At most one control-bar popup (speed or quality) is open at a time. On a
 *  phone, Back closes it. */
export function usePlayerMenu() {
  const [openMenu, setOpenMenu] = useState<PlayerMenu | null>(null);
  const toggleMenu = useCallback((menu: PlayerMenu) => {
    setOpenMenu((open) => (open === menu ? null : menu));
  }, []);
  const closeMenu = useCallback((menu: PlayerMenu) => {
    setOpenMenu((open) => (open === menu ? null : open));
  }, []);
  const isMobile = useIsMobile();
  useBackToClose(openMenu !== null && isMobile, () => setOpenMenu(null));
  return { openMenu, menuOpen: openMenu !== null, toggleMenu, closeMenu };
}

/**
 * Something was picked from a menu: close it. Picked with the keyboard (a
 * click with no pointer), the menu's button takes the focus back; after a
 * real click it does not, so Space still plays and pauses.
 */
export function closeAfterPick(
  e: { detail: number },
  onClose: () => void,
  triggerRef: RefObject<HTMLElement | null>
) {
  onClose();
  if (e.detail === 0) triggerRef.current?.focus({ preventScroll: true });
}
