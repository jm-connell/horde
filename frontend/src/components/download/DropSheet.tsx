import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import { useIsMobile } from "../../hooks/useIsMobile";
import { useMenuKeyboard } from "../../hooks/useMenuKeyboard";
import { EASE_FLUID } from "../../motion";
import { UI_MENU_SURFACE } from "../../uiMenu";
import Collapse from "../Collapse";
import LiquidGlass from "../LiquidGlass";

const OPEN_MS = 300;
const CLOSE_MS = 200;
const FOLD_MS = 300;
const EDGE_PX = 16;
/** Dragged down this far, letting go closes the sheet. */
const DRAG_CLOSE_PX = 80;

function stillMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The bottom of the player on screen, which the backdrop leaves bright. */
function playerBottom(): number {
  const player = document.querySelector("[data-watch-player]");
  return Math.max(0, player?.getBoundingClientRect().bottom ?? 0);
}

/**
 * A panel of a button: on a phone a sheet from the bottom of the screen, on a
 * wider one a window that unfolds down from the button (never up, over the
 * video; the page scrolls to it when there is no room). Closing, it folds into
 * `foldInto` when that is set, else it goes back the way it came.
 *
 * It moves by transform and height only: an ancestor below full opacity would
 * drop the panel's blur, or its glass, until the fade ends (DESIGN.md).
 */
export default function DropSheet({
  open,
  onClose,
  label,
  triggerRef,
  foldInto,
  children,
}: {
  open: boolean;
  onClose: () => void;
  label: string;
  triggerRef: RefObject<HTMLElement | null>;
  /** The mark the panel shrinks into as it closes; null: it just closes. */
  foldInto: RefObject<Element | null> | null;
  children: ReactNode;
}) {
  const isMobile = useIsMobile();
  const [present, setPresent] = useState(open);
  const [unfolded, setUnfolded] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const surfaceRef = useRef<HTMLDivElement>(null);
  const moving = useRef<Animation | null>(null);
  const drag = useRef<{ from: number; by: number } | null>(null);
  /** The press on the grip moved it, so the click that follows is no press. */
  const dragged = useRef(false);
  const foldRef = useRef(foldInto);
  foldRef.current = foldInto;
  // It leaves as it was: what the press changed would resize it on the way,
  // and put another button under a second tap.
  const shown = useRef(children);
  if (open) shown.current = children;
  if (open && !present) setPresent(true);

  useMenuKeyboard(surfaceRef, open && present && (isMobile || unfolded), {
    kind: "popup",
    label,
    onClose,
    triggerRef,
  });

  // In: the sheet slides up; the window unfolds (Collapse) once it is there.
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!open || !box) return;
    moving.current?.cancel();
    moving.current = null;
    box.style.transform = "";
    // In a narrow column its left end would be off the screen.
    box.style.right = "";
    const left = isMobile ? EDGE_PX : box.getBoundingClientRect().left;
    if (left < EDGE_PX) box.style.right = `${left - EDGE_PX}px`;
    if (isMobile && !stillMotion())
      moving.current = box.animate(
        [{ transform: "translateY(100%)" }, { transform: "none" }],
        { duration: OPEN_MS, easing: EASE_FLUID }
      );
  }, [open, present, isMobile]);
  useEffect(() => {
    if (!open || !present) return;
    setUnfolded(true);
    if (isMobile) return;
    // Its full height is known from the start, while it is still folded.
    const box = boxRef.current;
    const surface = surfaceRef.current;
    if (!box || !surface) return;
    const over =
      box.getBoundingClientRect().top +
      surface.offsetHeight +
      16 -
      window.innerHeight;
    if (over > 0)
      window.scrollBy({
        top: over,
        behavior: stillMotion() ? "auto" : "smooth",
      });
  }, [open, present, isMobile]);

  // Out.
  useEffect(() => {
    if (open || !present) return;
    const box = boxRef.current;
    const mark = foldRef.current?.current;
    const gone = () => {
      setUnfolded(false);
      setPresent(false);
    };
    if (!box || stillMotion()) {
      gone();
      return;
    }
    const dragged = drag.current?.by ?? 0;
    drag.current = null;
    if (mark) {
      const from = box.getBoundingClientRect();
      const to = mark.getBoundingClientRect();
      const x = to.left + to.width / 2 - (from.left + from.width / 2);
      const y = to.top + to.height / 2 - (from.top + from.height / 2);
      moving.current = box.animate(
        [
          { transform: `translateY(${dragged}px)` },
          {
            transform: `translate(${x}px, ${y + dragged}px) scale(${
              to.width / from.width
            }, ${to.height / from.height})`,
          },
        ],
        {
          duration: FOLD_MS,
          easing: "cubic-bezier(0.5, 0, 0.2, 1)",
          // Until it is taken away, or it is back at full size for a frame.
          fill: "forwards",
        }
      );
    } else if (isMobile) {
      moving.current = box.animate(
        [
          { transform: `translateY(${dragged}px)` },
          { transform: "translateY(100%)" },
        ],
        { duration: CLOSE_MS, easing: "ease-in", fill: "forwards" }
      );
    } else {
      setUnfolded(false);
      const timer = window.setTimeout(gone, CLOSE_MS);
      return () => window.clearTimeout(timer);
    }
    const out = moving.current;
    out.onfinish = gone;
    return () => {
      out.onfinish = null;
    };
  }, [open, present, isMobile]);

  // A press outside closes the window (the sheet has its backdrop). Not while a
  // dialog the panel opened is over it.
  useEffect(() => {
    if (!open || isMobile) return;
    const onPress = (e: globalThis.PointerEvent) => {
      const at = e.target;
      if (!(at instanceof Element)) return;
      if (boxRef.current?.contains(at) || triggerRef.current?.contains(at))
        return;
      if (document.querySelector("[aria-modal='true']")) return;
      onClose();
    };
    document.addEventListener("pointerdown", onPress);
    return () => document.removeEventListener("pointerdown", onPress);
  }, [open, isMobile, onClose, triggerRef]);

  const onGrab = (e: PointerEvent<HTMLButtonElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    moving.current?.cancel();
    drag.current = { from: e.clientY, by: 0 };
    dragged.current = false;
  };
  const onDrag = (e: PointerEvent) => {
    if (!drag.current || !boxRef.current) return;
    drag.current.by = Math.max(0, e.clientY - drag.current.from);
    if (drag.current.by > 4) dragged.current = true;
    boxRef.current.style.transform = `translateY(${drag.current.by}px)`;
  };
  const onDrop = useCallback(() => {
    const box = boxRef.current;
    const by = drag.current?.by ?? 0;
    if (!box || !drag.current) return;
    if (by > DRAG_CLOSE_PX) {
      onClose();
      return;
    }
    drag.current = null;
    box.style.transform = "";
    if (by && !stillMotion())
      moving.current = box.animate(
        [{ transform: `translateY(${by}px)` }, { transform: "none" }],
        { duration: CLOSE_MS, easing: EASE_FLUID }
      );
  }, [onClose]);

  if (!present) return null;

  const surface = (
    <div
      ref={surfaceRef}
      role="dialog"
      aria-label={label}
      data-horde="download-panel"
      className={`ui-glass-host relative ${open ? "" : "pointer-events-none"} ${UI_MENU_SURFACE} ${
        isMobile
          ? // On its side a phone is low: the contents scroll, with room to tap beside it.
            "flex max-h-[88dvh] flex-col rounded-t-2xl rounded-b-none border-b-0 pr-[max(1rem,env(safe-area-inset-right))] pb-[calc(1.25rem+env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))]"
          : "rounded-xl! p-3.5"
      }`}
    >
      <LiquidGlass cards edges={isMobile ? ["top"] : undefined} />
      {isMobile && (
        <button
          type="button"
          aria-label="Close"
          onClick={() => {
            if (dragged.current) {
              dragged.current = false;
              return;
            }
            onClose();
            triggerRef.current?.focus({ preventScroll: true });
          }}
          onPointerDown={onGrab}
          onPointerMove={onDrag}
          onPointerUp={onDrop}
          onPointerCancel={onDrop}
          className="relative -mx-4 block w-[calc(100%+2rem)] shrink-0 cursor-grab touch-none pt-3 pb-4"
        >
          <span className="mx-auto block h-1 w-10 rounded-full bg-gray-600" />
        </button>
      )}
      <div
        className={`relative ${isMobile ? "min-h-0 overflow-y-auto overscroll-contain" : ""}`}
      >
        {shown.current}
      </div>
    </div>
  );

  if (!isMobile)
    return (
      <div
        ref={boxRef}
        className="absolute top-full right-0 z-40 mt-2 w-136 max-w-[calc(100vw-2rem)]"
      >
        <Collapse
          open={open ? unfolded : foldInto != null}
          durationClass="duration-200"
          className="opacity-100! motion-reduce:transition-none"
        >
          {surface}
        </Collapse>
      </div>
    );
  return createPortal(
    <>
      <div
        aria-hidden
        data-horde="download-backdrop"
        onClick={onClose}
        className={`fixed inset-0 z-50 touch-none ${open ? "" : "pointer-events-none"}`}
      >
        <div
          className={`absolute inset-x-0 bottom-0 transition-colors duration-200 starting:bg-transparent ${
            open
              ? // Glass over a dimmed page has nothing to show.
                "bg-black/40 in-data-[liquid-glass=on]:bg-black/20"
              : "bg-transparent"
          }`}
          style={{ top: playerBottom() }}
        />
      </div>
      <div ref={boxRef} className="fixed inset-x-0 bottom-0 z-50">
        {surface}
      </div>
    </>,
    document.body
  );
}
