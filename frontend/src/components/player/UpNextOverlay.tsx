import { Toggle } from "../../pages/settings/ui";
import { AnimatedCircularProgressBar } from "../AnimatedCircularProgressBar";
import { button } from "../buttons";
import { PlayIcon } from "../icons";
import RollingNumber from "../RollingNumber";
import { secondsText } from "../rollingNumber";
import type { UpNext } from "../videoPlayerTypes";

interface Props {
  upNext: UpNext;
  /** Ultrawide video: a strip of the picture is enough. */
  compact: boolean;
  autoplayRelated: boolean;
  onAutoplayRelatedChange?: (enabled: boolean) => void;
  onPlayNow?: () => void;
  onCancel?: () => void;
}

/**
 * Countdown card shown over the player when the next video is about to start: a
 * ring runs down beside a video row, with the actions under it on a phone and
 * beside the poster where the player is wide.
 */
export default function UpNextOverlay({
  upNext,
  compact,
  autoplayRelated,
  onAutoplayRelatedChange,
  onPlayNow,
  onCancel,
}: Props) {
  return (
    <div className="ui-up-next-scrim absolute inset-0 z-30 flex items-center justify-center bg-black/65 px-2 py-1 [container-type:size]">
      {/* Wide pictures have room for the actions beside the poster. In a
          shallow picture the details give up space before the controls. */}
      <div
        data-horde="up-next-card"
        className={`ui-panel ui-panel-legible grid max-h-full w-full max-w-xl grid-rows-[auto_minmax(2rem,1fr)_auto] items-center gap-x-3 gap-y-1 overflow-y-auto rounded-xl bg-ink-900 p-2 shadow-2xl ring-1 ring-ink-700 @xs:mx-2 [@container(min-height:11rem)]:gap-y-2 [@container(min-height:13rem)]:p-3 [@container(min-height:16rem)]:gap-4 [@container(min-height:16rem)]:p-4 ${
          upNext.poster
            ? "grid-cols-[32%_minmax(0,1fr)] @lg:grid-cols-[42%_minmax(0,1fr)]"
            : "grid-cols-1"
        }`}
      >
        <div className="col-span-full flex items-center gap-2 text-xs leading-tight font-semibold text-gray-100 [@container(min-height:12rem)]:text-sm">
          Playing next
          {upNext.seconds > 0 && (
            <>
              <span className="sr-only">in</span>
              <AnimatedCircularProgressBar
                max={8}
                value={upNext.seconds}
                strokeWidth={7}
                className="relative order-first size-8 shrink-0 [@container(min-height:16rem)]:size-10"
              >
                <RollingNumber
                  value={upNext.seconds}
                  format={secondsText}
                  className="text-xs [@container(min-height:16rem)]:text-sm"
                />
              </AnimatedCircularProgressBar>
            </>
          )}
          {onAutoplayRelatedChange && (
            <label className="ml-auto flex min-w-0 cursor-pointer items-center justify-end gap-2 text-right text-xs leading-tight font-normal text-gray-300">
              <span className="@max-[17rem]:sr-only">Autoplay related</span>
              <Toggle
                checked={autoplayRelated}
                onChange={() => onAutoplayRelatedChange(!autoplayRelated)}
              />
            </label>
          )}
        </div>
        {upNext.poster && (
          <img
            decoding="async"
            width={320}
            height={180}
            src={upNext.poster}
            alt=""
            className={`aspect-video max-h-full min-h-0 w-full rounded-lg bg-ink-800 object-cover @lg:row-span-2 ${
              compact ? "@lg:max-h-[min(6rem,50cqh)]" : "@lg:max-h-[50cqh]"
            }`}
          />
        )}
        <div className="max-h-full min-h-0 min-w-0 overflow-y-auto">
          <p className="line-clamp-1 wrap-anywhere text-sm leading-snug font-medium text-gray-100 [@container(min-height:12.5rem)]:line-clamp-2 @lg:text-base">
            {upNext.title}
          </p>
          {upNext.channel && (
            <p className="mt-0.5 truncate text-xs leading-tight text-muted">
              {upNext.channel}
            </p>
          )}
        </div>
        <div className="grid grid-cols-2 gap-2 @max-lg:col-span-full">
          <button
            type="button"
            onClick={onPlayNow}
            className={`${button("primary", "sm")} flex min-h-9 items-center justify-center gap-1.5 [@container(min-height:12rem)]:min-h-11`}
          >
            <PlayIcon className="@max-[17rem]:hidden" />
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
      </div>
    </div>
  );
}
