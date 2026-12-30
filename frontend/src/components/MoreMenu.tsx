import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { FlipMenuPanel, useFlipMenu } from "../hooks/useFlipMenu";
import { button } from "./buttons";
import { ProgressRing } from "./downloadIcons";
import { MoreIcon } from "./icons";
import { MenuScroll } from "./MenuFlyout";

/** The ••• button under a video and its menu. */
export default function MoreMenu({
  align,
  estimatedHeight,
  inline = false,
  progress = null,
  triggerRef,
  children,
}: {
  align: "left" | "right";
  estimatedHeight: number;
  /** Bare dots at the end of a line of text (a phone), not a button in a row. */
  inline?: boolean;
  /** 0 to 1 while something downloads: its ring sits beside the dots. */
  progress?: number | null;
  /** Given when something else opens from the button, or returns to it. */
  triggerRef?: RefObject<HTMLButtonElement | null>;
  /** The items; `close` before what they do. */
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  const { flip, anchorRef } = useFlipMenu(open, close, estimatedHeight);
  const ownRef = useRef<HTMLButtonElement>(null);
  const ref = triggerRef ?? ownRef;

  useEffect(() => {
    if (!open) return;
    const onPress = (e: MouseEvent) => {
      const at = e.target as Element;
      if (anchorRef.current?.contains(at)) return;
      if (at.closest("[data-horde='flip-menu']")) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", onPress);
    return () => document.removeEventListener("mousedown", onPress);
  }, [open, anchorRef]);

  return (
    <div ref={anchorRef} className="relative">
      <button
        ref={ref}
        type="button"
        onClick={() => setOpen((v) => !v)}
        title="More actions"
        aria-label={
          progress === null
            ? "More actions"
            : `More actions, downloading ${Math.round(progress * 100)}%`
        }
        aria-haspopup="menu"
        aria-expanded={open}
        className={
          inline
            ? // 44px to tap, in a line of small text: the margins take back what
              // the dots do not fill, so they end where the page's text does.
              // At the right no more than a phone's gutter: past the edge, the
              // page could be scrolled sideways, which stops the swipe back.
              "-my-3 -mr-3 flex h-11 min-w-11 items-center justify-end gap-2 rounded-lg pr-3 pl-4 text-gray-300 hover:text-accent"
            : button("secondary")
        }
      >
        {progress !== null && (
          <span className="text-accent">
            <ProgressRing progress={progress} />
          </span>
        )}
        <MoreIcon className={inline ? "h-4 w-4" : ""} />
      </button>
      <FlipMenuPanel
        open={open}
        flip={flip}
        align={align}
        className="w-52"
        menu={{ label: "Video actions", onClose: close, triggerRef: ref }}
      >
        <MenuScroll className="max-h-[min(24rem,calc(100dvh-2rem))]">
          {children(close)}
        </MenuScroll>
      </FlipMenuPanel>
    </div>
  );
}
