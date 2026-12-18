import { useState, type CSSProperties } from "react";
import { REST, rollTo, slots } from "./rollingNumber";

function Digit({ digit, up }: { digit: number; up: boolean }) {
  const [wheel, setWheel] = useState({
    digit,
    pos: REST + digit,
    moving: false,
  });
  if (wheel.digit !== digit) {
    const next = rollTo(wheel.pos, digit, up);
    setWheel({ digit, pos: next.pos, moving: next.animate });
  }
  return (
    <span
      className="rolling-digit"
      data-moving={wheel.moving || undefined}
      style={{ "--pos": wheel.pos } as CSSProperties}
      onTransitionEnd={(e) => {
        e.stopPropagation();
        // Back to the middle run (the same digit), without a transition.
        setWheel((w) => ({ ...w, pos: REST + w.digit, moving: false }));
      }}
    >
      <span className="rolling-digit__glyph">{digit}</span>
      <span className="rolling-digit__wheel" aria-hidden="true" />
    </span>
  );
}

const plain = (n: number) => n.toLocaleString();

/**
 * A number that changes on its own (a live count, a progress figure): when it
 * changes, each digit that differs rolls to its new value like an odometer,
 * up the digits when the number grew and down when it shrank. It shows still
 * on first render, and under reduced motion the digits swap in place. The
 * element's text is the formatted number itself (each wheel is drawn by CSS),
 * so it reads, copies and matches in tests as plain text. Not for numbers the
 * user drives (sliders, the player's clock): those must follow at once.
 */
export default function RollingNumber({
  value,
  format = plain,
  className = "",
}: {
  value: number;
  /** The text shown: digits roll, every other character is fixed. */
  format?: (value: number) => string;
  className?: string;
}) {
  const [last, setLast] = useState({ value, up: true });
  // Object.is: a NaN that stays NaN must not set state on every render.
  if (!Object.is(last.value, value)) {
    setLast({ value, up: value > last.value });
  }
  return (
    <span className={`whitespace-nowrap tabular-nums ${className}`}>
      {slots(format(value)).map((slot) =>
        slot.digit == null ? (
          <span key={slot.key}>{slot.char}</span>
        ) : (
          <Digit key={slot.key} digit={slot.digit} up={last.up} />
        )
      )}
    </span>
  );
}
