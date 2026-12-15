import NumberFlow from "@number-flow/react";
import { EASE_FLUID } from "../motion";

// NumberFlow's own timing is a 900ms spring; Horde keeps to its one curve and
// under 300ms (DESIGN.md, Motion).
const ROLL = { duration: 300, easing: EASE_FLUID };
const FADE = { duration: 150, easing: "ease-out" };
// NumberFlow pads its digits above and below by half its mask height, room
// for the fade; give that back so a rolling count keeps the line (and a
// badge its height) that the plain number had.
const SAME_LINE = {
  marginBlock:
    "calc(-1 * round(nearest, calc(var(--number-flow-mask-height, 0.25em) / 2), 1px))",
};

/**
 * Digits that roll to a new value (NumberFlow), for a count that changes
 * while it is on screen. Still on first render and under reduced motion.
 * Decoration only: NumberFlow keeps every digit 0-9 in its shadow DOM, so
 * pair it with the plain text for screen readers and text search, as
 * `RollingNumber` does.
 */
export function RollingDigits({
  value,
  suffix,
  locales,
}: {
  value: number;
  suffix?: string;
  locales?: string;
}) {
  return (
    <NumberFlow
      value={value}
      suffix={suffix}
      locales={locales}
      aria-hidden="true"
      className="tabular-nums"
      style={SAME_LINE}
      transformTiming={ROLL}
      spinTiming={ROLL}
      opacityTiming={FADE}
    />
  );
}

/** A count whose digits roll when it changes; read as the plain number. */
export default function RollingNumber({
  value,
  suffix = "",
}: {
  value: number;
  suffix?: string;
}) {
  return (
    <>
      <span className="sr-only">
        {value.toLocaleString()}
        {suffix}
      </span>
      <RollingDigits value={value} suffix={suffix} />
    </>
  );
}
