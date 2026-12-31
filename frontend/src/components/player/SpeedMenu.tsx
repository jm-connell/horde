import { useRef, type KeyboardEvent } from "react";
import { MenuFlyout, MenuScroll } from "../MenuFlyout";
import { SPEED_STEPS } from "./constants";
import { playerChromeBtn, playerMenuItem } from "./playerChrome";
import { closeAfterPick, usePlayerMenuRoom } from "./usePlayerMenu";

interface Props {
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  rate: number;
  onRateChange: (rate: number) => void;
}

const COLUMNS = 3;
const ARROW_STEP: Record<string, number> = {
  ArrowLeft: -1,
  ArrowRight: 1,
  ArrowUp: -COLUMNS,
  ArrowDown: COLUMNS,
};

/** The arrow keys go from preset to preset; the player does not get them. */
function onPresetKeyDown(e: KeyboardEvent<HTMLButtonElement>) {
  const step = ARROW_STEP[e.key];
  if (!step) return;
  e.preventDefault();
  e.stopPropagation();
  const presets = Array.from(e.currentTarget.parentElement?.children ?? []);
  const next = presets[presets.indexOf(e.currentTarget) + step];
  if (next instanceof HTMLElement) next.focus();
}

/** Playback speed chip with preset buttons, which close the menu, and a fine
 * slider, which does not. */
export default function SpeedMenu({
  open,
  onToggle,
  onClose,
  rate,
  onRateChange,
}: Props) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const room = usePlayerMenuRoom(open, triggerRef);
  return (
    <div className="relative" data-player-menu>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={onToggle}
        className={`${playerChromeBtn(rate !== 1 || open)} tabular-nums`}
        title="Playback speed"
      >
        {rate}x
      </button>
      <MenuFlyout
        open={open}
        className="absolute bottom-9 right-0 z-10 w-40"
        style={room}
        menu={{
          kind: "popup",
          label: "Playback speed",
          onClose,
          triggerRef,
        }}
      >
        <MenuScroll className="max-h-(--player-menu-room) p-3">
          <div className="mb-2 grid grid-cols-3 gap-1">
            {SPEED_STEPS.map((s) => (
              <button
                type="button"
                key={s}
                onClick={(e) => {
                  onRateChange(s);
                  closeAfterPick(e, onClose, triggerRef);
                }}
                onKeyDown={onPresetKeyDown}
                data-autofocus={rate === s || undefined}
                aria-pressed={rate === s}
                className={`${playerMenuItem(rate === s)} tabular-nums`}
              >
                {s}x
              </button>
            ))}
          </div>
          <input
            type="range"
            min={0.25}
            max={3}
            step={0.05}
            value={rate}
            onChange={(e) => onRateChange(Number(e.target.value))}
            data-autofocus={!SPEED_STEPS.includes(rate) || undefined}
            aria-label="Playback speed"
            className="accent-scrubber w-full"
          />
        </MenuScroll>
      </MenuFlyout>
    </div>
  );
}
