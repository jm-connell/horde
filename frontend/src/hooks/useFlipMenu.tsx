import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { MenuFlyout, useMenuPresence } from "../components/MenuFlyout";
import { useMenuBackToClose } from "./useMenuBackToClose";
import type { MenuBehavior } from "./useMenuKeyboard";

type Flip = "down" | "up";

const MENU_GAP_PX = 4;
/** Closest a menu may sit to the left or right edge of the window. */
const MENU_EDGE_PX = 8;

/**
 * Prefer opening up unless there is clearly enough space below.
 * Attach `anchorRef` to the relative menu wrapper so measurement works.
 * On a phone or tablet, Back closes the menu instead of leaving the page.
 */
export function useFlipMenu(
  open: boolean,
  onClose: () => void,
  estimatedHeight = 280
): { flip: Flip; anchorRef: RefObject<HTMLDivElement | null> } {
  const [flip, setFlip] = useState<Flip>("up");
  const anchorRef = useRef<HTMLDivElement>(null!);
  useMenuBackToClose(open, onClose);

  useLayoutEffect(() => {
    if (!open) return;
    const el = anchorRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    const spaceAbove = rect.top;
    // Open down only when there is plenty of room underneath.
    if (spaceBelow >= estimatedHeight + 24) {
      setFlip("down");
    } else if (spaceAbove > spaceBelow) {
      setFlip("up");
    } else {
      setFlip(spaceBelow >= spaceAbove ? "down" : "up");
    }
  }, [open, estimatedHeight]);

  return { flip, anchorRef };
}

/**
 * Side for a menu that is already open: the one it is on for as long as it
 * fits there, so it does not jump about while the page scrolls, else the
 * roomier one.
 */
export function openMenuSide(
  rect: Pick<DOMRect, "top" | "bottom">,
  side: Flip,
  menuHeight: number,
  viewportHeight: number
): Flip {
  const above = rect.top;
  const below = viewportHeight - rect.bottom;
  const room = side === "down" ? below : above;
  if (room >= menuHeight + MENU_GAP_PX) return side;
  return below >= above ? "down" : "up";
}

/**
 * Viewport-fixed coords so `.ui-menu` is not flattened by a parent `.ui-panel`.
 * Once the menu's width is known, it is shifted back inside the window when
 * aligning it to the trigger would run it off an edge (a trigger near the
 * right edge of a phone screen).
 */
export function flipMenuFixedStyle(
  rect: Pick<DOMRect, "top" | "bottom" | "left" | "right" | "width">,
  flip: Flip,
  align: "left" | "right",
  viewport: { width: number; height: number },
  menuWidth?: number,
  gap = MENU_GAP_PX
): CSSProperties {
  const style: CSSProperties = { minWidth: rect.width };
  if (flip === "down") style.top = rect.bottom + gap;
  else style.bottom = viewport.height - rect.top + gap;
  const inside = (offset: number) =>
    menuWidth === undefined
      ? offset
      : Math.max(
          MENU_EDGE_PX,
          Math.min(offset, viewport.width - menuWidth - MENU_EDGE_PX)
        );
  if (align === "left") style.left = inside(rect.left);
  else style.right = inside(viewport.width - rect.right);
  return style;
}

export function FlipMenuPanel({
  open,
  flip,
  align = "left",
  className = "",
  menu,
  children,
}: {
  open: boolean;
  flip: Flip;
  align?: "left" | "right";
  className?: string;
  /** Forwarded to MenuFlyout: role, keyboard and focus behaviour. */
  menu?: MenuBehavior;
  children: ReactNode;
}) {
  const markerRef = useRef<HTMLSpanElement>(null);
  const menuId = useId();
  const [coords, setCoords] = useState<CSSProperties | null>(null);
  const present = useMenuPresence(open);

  useLayoutEffect(() => {
    if (!present) {
      setCoords(null);
      return;
    }
    const anchor = markerRef.current?.parentElement;
    if (!anchor) return;

    let side = flip;
    let placed = "";
    let frame = 0;
    // Every frame while open, not on scroll and resize alone: no event says
    // that the page moved under the menu, as when a player gets its full size.
    const place = () => {
      const rect = anchor.getBoundingClientRect();
      const viewport = { width: window.innerWidth, height: window.innerHeight };
      // Not rendered on the first pass; the next frame measures it. The
      // surface has its full height from the start, while the menu unfolds.
      const menu = document.getElementById(menuId);
      const surface = menu?.querySelector<HTMLElement>(".ui-menu");
      if (surface) {
        // All of a list that scrolls for want of room counts.
        const list = surface.querySelector<HTMLElement>("[data-menu-room]");
        const hidden = list ? list.scrollHeight - list.clientHeight : 0;
        const height = surface.offsetHeight + hidden;
        side = openMenuSide(rect, side, height, viewport.height);
      }
      const room =
        (side === "down" ? viewport.height - rect.bottom : rect.top) -
        MENU_GAP_PX -
        MENU_EDGE_PX;
      const style = {
        ...flipMenuFixedStyle(rect, side, align, viewport, menu?.offsetWidth),
        // How high it can be there: a long one scrolls inside that.
        "--menu-room": `${Math.max(0, Math.floor(room))}px`,
      } as CSSProperties;
      const key = JSON.stringify(style);
      if (key !== placed) {
        placed = key;
        setCoords(style);
      }
      frame = window.requestAnimationFrame(place);
    };
    place();
    return () => window.cancelAnimationFrame(frame);
  }, [present, flip, align, menuId]);

  return (
    <>
      <span ref={markerRef} hidden />
      {present &&
        coords &&
        typeof document !== "undefined" &&
        createPortal(
          <MenuFlyout
            open={open}
            unmountOnExit={false}
            menu={menu}
            id={menuId}
            data-horde="flip-menu"
            className={`fixed z-80 ${className}`}
            style={coords}
            onMouseDown={(e) => e.stopPropagation()}
          >
            {children}
          </MenuFlyout>,
          document.body
        )}
    </>
  );
}
