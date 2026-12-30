import { useId } from "react";
import type { UpNext } from "../videoPlayerTypes";
import { button } from "../buttons";

interface Props {
  upNext: UpNext;
  /** Ultrawide video: a strip of the picture is enough. */
  compact: boolean;
  autoplayRelated: boolean;
  onAutoplayRelatedChange?: (enabled: boolean) => void;
  onPlayNow?: () => void;
  onCancel?: () => void;
}

/** Countdown card shown over the player when the next video is about to start. */
export default function UpNextOverlay({
  upNext,
  compact,
  autoplayRelated,
  onAutoplayRelatedChange,
  onPlayNow,
  onCancel,
}: Props) {
  const autoplayRelatedId = useId();
  return (
    // The card fits the picture's height, down to a phone's: what matters least
    // goes first, never the buttons.
    <div className="ui-up-next-scrim absolute inset-0 z-30 flex items-center justify-center overflow-hidden bg-black/65 p-2 [container-type:size] sm:p-4">
      <div className="ui-panel ui-panel-legible flex max-h-full w-full max-w-sm flex-col overflow-hidden rounded-xl border border-ink-700 bg-ink-900 shadow-2xl ring-1 ring-ink-600">
        {upNext.poster && (
          <div
            className={`hidden h-22 w-full shrink-0 overflow-hidden bg-ink-800 [@container(min-height:18rem)]:block ${
              compact
                ? ""
                : "[@container(min-height:27rem)]:aspect-video [@container(min-height:27rem)]:h-auto"
            }`}
          >
            <img
              decoding="async"
              width={320}
              height={180}
              src={upNext.poster}
              alt=""
              className="h-full w-full object-cover opacity-90"
            />
          </div>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto p-3 [@container(min-height:18rem)]:p-4">
          <p className="text-xs font-semibold uppercase tracking-wide text-accent">
            Playing next
            {upNext.seconds > 0 ? ` in ${upNext.seconds}s` : ""}
          </p>
          <p className="mt-1 line-clamp-1 text-sm font-medium text-gray-100 [@container(min-height:14rem)]:line-clamp-2">
            {upNext.title}
          </p>
          {upNext.channel && (
            <p className="mt-0.5 hidden truncate text-xs text-muted [@container(min-height:9rem)]:block">
              {upNext.channel}
            </p>
          )}
          {upNext.note && (
            <p className="mt-0.5 hidden truncate text-xs text-accent/80 [@container(min-height:10rem)]:block">
              {upNext.note}
            </p>
          )}
          <div className="mt-3 flex items-center gap-3">
            <button
              type="button"
              onClick={onPlayNow}
              className={`${button("primary", "sm")} flex-1`}
            >
              Play now
            </button>
            <button
              type="button"
              onClick={onCancel}
              className={button("secondary", "sm")}
            >
              Cancel
            </button>
          </div>
          {onAutoplayRelatedChange && (
            <label
              htmlFor={autoplayRelatedId}
              className="mt-3 hidden items-center justify-between gap-3 border-t border-ink-700 pt-3 [@container(min-height:12rem)]:flex"
            >
              <span className="text-xs text-gray-400">Autoplay related</span>
              <button
                id={autoplayRelatedId}
                type="button"
                role="switch"
                aria-checked={autoplayRelated}
                onClick={() => onAutoplayRelatedChange(!autoplayRelated)}
                className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
                  autoplayRelated ? "bg-accent" : "bg-ink-700"
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${
                    autoplayRelated ? "translate-x-4" : "translate-x-0"
                  }`}
                />
              </button>
            </label>
          )}
        </div>
      </div>
    </div>
  );
}
