import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useState,
  type CSSProperties,
  type RefObject,
} from "react";
import { useMenuBackToClose } from "../../hooks/useMenuBackToClose";

export type PlayerMenu = "speed" | "quality";

/** At most one control-bar popup (speed or quality) is open at a time. A press
 *  beside it closes it, and on a phone or tablet Back does too. */
export function usePlayerMenu() {
  const [openMenu, setOpenMenu] = useState<PlayerMenu | null>(null);
  const toggleMenu = useCallback((menu: PlayerMenu) => {
    setOpenMenu((open) => (open === menu ? null : menu));
  }, []);
  const closeMenu = useCallback((menu: PlayerMenu) => {
    setOpenMenu((open) => (open === menu ? null : open));
  }, []);
  const closeMenus = useCallback(() => setOpenMenu(null), []);
  const menuOpen = openMenu !== null;
  useMenuBackToClose(menuOpen, closeMenus);
  useEffect(() => {
    if (!menuOpen) return;
    const onPress = (e: PointerEvent) => {
      const el = e.target as Element;
      // The picture closes it itself (VideoPlayer), instead of what a click or
      // tap on it does otherwise.
      if (el.tagName === "VIDEO" || el.closest("[data-player-menu]")) return;
      closeMenus();
    };
    document.addEventListener("pointerdown", onPress);
    return () => document.removeEventListener("pointerdown", onPress);
  }, [menuOpen, closeMenus]);
  return { openMenu, menuOpen, toggleMenu, closeMenu, closeMenus };
}

/**
 * How high a popup over its button may be: up to the top of the player, which
 * cuts off what goes past it (a phone's picture is lower than a full list of
 * qualities). Kept while it is open, so turning the phone fits it again.
 */
export function usePlayerMenuRoom(
  open: boolean,
  triggerRef: RefObject<HTMLElement | null>
) {
  const [room, setRoom] = useState<number | null>(null);
  useLayoutEffect(() => {
    const trigger = triggerRef.current;
    const player = trigger?.closest(".player-controlbar")?.parentElement;
    if (!open || !trigger || !player) return;
    const measure = () =>
      setRoom(
        trigger.getBoundingClientRect().bottom -
          player.getBoundingClientRect().top
      );
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(player);
    return () => ro.disconnect();
  }, [open, triggerRef]);
  // Less the button and the gap over it (`bottom-9`), and a margin on top.
  return room === null
    ? undefined
    : ({
        "--player-menu-room": `calc(${room}px - 2.75rem)`,
      } as CSSProperties);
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
