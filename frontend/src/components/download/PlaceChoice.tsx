import type { ReactNode } from "react";
import type { PlaceId } from "./places";

export interface PlaceChoiceOption {
  id: PlaceId;
  name: string;
  detail: string;
  icon: ReactNode;
  progress?: number | null;
  failed?: boolean;
}

/** The cards that choose where a download goes (the panel, the Download page). */
export default function PlaceChoice({
  options,
  value,
  onChange,
  label = "Where to save it",
}: {
  options: PlaceChoiceOption[];
  value: PlaceId;
  onChange: (place: PlaceId) => void;
  label?: string;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={`grid gap-2 ${options.length > 1 ? "grid-cols-2" : "grid-cols-1"}`}
    >
      {options.map((o) => {
        const chosen = o.id === value;
        return (
          <button
            key={o.id}
            type="button"
            aria-pressed={chosen}
            data-autofocus={chosen || undefined}
            data-horde="download-place"
            data-place={o.id}
            onClick={() => onChange(o.id)}
            className={`relative @container flex min-w-0 items-center gap-3 overflow-hidden rounded-lg border bg-ink-800/50 px-3 py-2.5 text-left text-sm transition-colors duration-150 ${
              chosen
                ? "border-accent bg-linear-to-r from-accent/12 to-accent/12 text-accent"
                : "border-ink-600 text-gray-200 hover:border-gray-500"
            }`}
          >
            <span className="shrink-0 @max-[7.5em]:hidden">{o.icon}</span>
            <span className="min-w-0 @max-[7.5em]:w-full @max-[7.5em]:text-center">
              <span className="block font-medium">{o.name}</span>
              <span
                className={`block text-xs tabular-nums ${
                  o.failed
                    ? "text-danger"
                    : chosen
                      ? "text-accent"
                      : "text-gray-300"
                }`}
              >
                {o.detail}
              </span>
            </span>
            {o.progress != null && (
              <span
                aria-hidden
                className="absolute inset-x-0 bottom-0 h-0.75 origin-left bg-accent transition-transform duration-300 ease-linear"
                style={{ transform: `scaleX(${o.progress})` }}
              />
            )}
          </button>
        );
      })}
    </div>
  );
}
