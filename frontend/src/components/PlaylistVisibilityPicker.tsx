import { useId } from "react";
import type { PlaylistVisibility } from "../types";

const OPTIONS: { value: PlaylistVisibility; label: string; hint: string }[] = [
  { value: "public", label: "App-wide", hint: "Everyone can see it." },
  { value: "private", label: "Private", hint: "Only you can see it." },
];

/**
 * App-wide or Private, as a two-option radio group. App-wide is disabled for an
 * account without the Manage playlists permission (the server refuses it too).
 */
export default function PlaylistVisibilityPicker({
  value,
  onChange,
  canShare,
  disabled = false,
}: {
  value: PlaylistVisibility;
  onChange: (next: PlaylistVisibility) => void;
  /** Whether this account may make an App-wide playlist. */
  canShare: boolean;
  disabled?: boolean;
}) {
  const name = useId();
  return (
    // Browsers do not lay a legend out in a row, so a span shows its text: beside
    // the options on a phone where there is room, above them otherwise.
    <fieldset className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5 sm:block">
      <legend className="sr-only">Visibility</legend>
      <span aria-hidden className="text-sm text-gray-400 sm:mb-1.5 sm:block">
        Visibility
      </span>
      <div className="inline-flex rounded-lg border border-ink-700 bg-ink-950 p-0.5">
        {OPTIONS.map((option) => {
          const blocked = option.value === "public" && !canShare;
          return (
            <label
              key={option.value}
              title={
                blocked
                  ? "Sharing playlists with everyone needs the Manage playlists permission"
                  : option.hint
              }
              className={`cursor-pointer rounded-md px-3 py-1 text-sm has-focus-visible:ring-2 has-focus-visible:ring-accent ${
                value === option.value
                  ? "bg-accent/15 font-medium text-accent"
                  : "text-gray-400 hover:text-gray-200"
              } ${blocked || disabled ? "cursor-not-allowed opacity-50" : ""}`}
            >
              <input
                type="radio"
                name={name}
                className="sr-only"
                checked={value === option.value}
                disabled={blocked || disabled}
                onChange={() => onChange(option.value)}
              />
              {option.label}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
