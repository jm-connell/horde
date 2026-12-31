import { useRef } from "react";
import { MenuFlyout, MenuScroll } from "../MenuFlyout";
import { qualityMenuLabel, type QualityChoice } from "../videoPlayerQuality";
import { playerChromeBtn, playerMenuItem } from "./playerChrome";
import { closeAfterPick, usePlayerMenuRoom } from "./usePlayerMenu";

interface Props {
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  /** The viewer's pick, or "auto". */
  choice: QualityChoice;
  /** Quality of the track playing now, when known. */
  activeQuality: number | null;
  /** Distinct short-side qualities offered by the stream. */
  heights: number[];
  onPick: (choice: QualityChoice) => void;
}

/** Stream quality chip and its radio menu (adaptive streams only), as wide as
 * its longest choice, with room at the right for the scroll thumb. */
export default function QualityMenu({
  open,
  onToggle,
  onClose,
  choice,
  activeQuality,
  heights,
  onPick,
}: Props) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const room = usePlayerMenuRoom(open, triggerRef);
  return (
    <div className="relative" data-player-menu>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={onToggle}
        className={`${playerChromeBtn(choice !== "auto" || open)} tabular-nums`}
        title="Stream quality"
      >
        {qualityMenuLabel(choice)}
        {choice === "auto" && activeQuality && (
          // Gone, not squeezed, where the bar has no room for it beside the
          // time: 22em is a bar with every other button a phone has.
          <span className="inline-block max-w-[clamp(0px,(100cqw-2rem-22em)*999,8em)] overflow-hidden whitespace-pre align-bottom">
            {` · ${qualityMenuLabel(activeQuality)}`}
          </span>
        )}
      </button>
      <MenuFlyout
        open={open}
        className="absolute bottom-9 right-0 z-10 w-max min-w-18"
        style={room}
        menu={{
          label: "Stream quality",
          onClose,
          triggerRef,
        }}
      >
        <MenuScroll className="flex max-h-(--player-menu-room) flex-col">
          <button
            type="button"
            role="menuitemradio"
            aria-checked={choice === "auto"}
            onClick={(e) => {
              onPick("auto");
              closeAfterPick(e, onClose, triggerRef);
            }}
            className={`${playerMenuItem(choice === "auto")} pr-4 text-left whitespace-nowrap`}
          >
            Auto
            {activeQuality && choice === "auto"
              ? ` · ${qualityMenuLabel(activeQuality)}`
              : ""}
          </button>
          {heights.map((h) => (
            <button
              key={h}
              type="button"
              role="menuitemradio"
              aria-checked={choice === h}
              onClick={(e) => {
                onPick(h);
                closeAfterPick(e, onClose, triggerRef);
              }}
              className={`${playerMenuItem(choice === h)} pr-4 text-left tabular-nums`}
            >
              {qualityMenuLabel(h)}
            </button>
          ))}
        </MenuScroll>
      </MenuFlyout>
    </div>
  );
}
