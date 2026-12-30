import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { button } from "../buttons";
import Collapse from "../Collapse";
import { DownloadStateIcon } from "../downloadIcons";
import RollingNumber from "../RollingNumber";
import { percentText } from "../rollingNumber";
import { EASE_FLUID } from "../../motion";
import DropSheet from "./DropSheet";
import PlaceChoice from "./PlaceChoice";
import {
  overallProgress,
  rememberedPlace,
  rememberPlace,
  type DownloadPlace,
  type PlaceAction,
  type PlaceId,
  type QualityOption,
} from "./places";

/** Under an outlined button's own colors, as the cards have: it is on glass. */
const CARD_FILL = "bg-linear-to-r from-ink-800/50 to-ink-800/50";

/** How many buttons share the row of each of `count`, at most `max`, with no
 *  row more than one longer than another. */
function rowLengths(count: number, max: number): number[] {
  const rows = Math.ceil(count / max);
  const short = Math.floor(count / rows);
  const long = count % rows;
  return Array.from({ length: rows }, (_, row) => {
    const length = short + (row < long ? 1 : 0);
    return Array<number>(length).fill(length);
  }).flat();
}

/** Every row full, whatever their number: on a phone up to four in one (three
 *  where the text is large for the screen), in a window six. The widths are in
 *  `em` of the text, which has a size setting of its own. */
function QualityChoice({
  options,
  value,
  onChange,
}: {
  options: QualityOption[];
  value: string | null;
  onChange?: (preset: string) => void;
}) {
  const [phone, narrow, wide] = [4, 3, 6].map((max) =>
    rowLengths(options.length, max)
  );
  return (
    <div className="@container pt-3 text-sm">
      <div role="group" aria-label="Quality" className="flex flex-wrap gap-2">
        {options.map((q, i) => {
          const chosen = q.preset === value;
          return (
            <button
              key={q.preset}
              type="button"
              aria-pressed={chosen}
              onClick={() => onChange?.(q.preset)}
              style={
                {
                  "--phone": phone[i],
                  "--narrow": narrow[i],
                  "--wide": wide[i],
                } as CSSProperties
              }
              className={`min-h-11 basis-[calc((100%-(var(--in-row)-1)*0.5rem)/var(--in-row)-0.01px)] rounded-lg border px-1 py-1 text-sm leading-tight whitespace-nowrap transition-colors duration-150 [--in-row:var(--phone)] @max-[17em]:[--in-row:var(--narrow)] @min-[35em]:[--in-row:var(--wide)] ${
                chosen
                  ? "border-accent bg-accent/12 font-semibold text-accent ring-1 ring-accent"
                  : "border-ink-600 bg-ink-800/50 text-gray-200 hover:border-gray-500"
              }`}
            >
              {q.label === "Audio only" ? (
                <>
                  Audio
                  <span className="@max-[35em]:sr-only"> only</span>
                </>
              ) : (
                q.label
              )}
              {q.size && (
                <span
                  className={`block text-xs font-normal ${chosen ? "" : "text-gray-300"}`}
                >
                  {q.size}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * The Download button of a video and its panel: where to save it, at what
 * quality. The same under streamed and library videos (`places` says what each
 * can do). While something downloads the button is its progress ring.
 */
export default function DownloadMenu({
  places,
  onShow,
  from,
  children,
}: {
  /** At least one. */
  places: DownloadPlace[];
  /** The place on show while the panel is open (null: closed). */
  onShow?: (place: PlaceId | null) => void;
  /** Opened by an item of that button's menu (a phone): it has no button of
   *  its own then, and closes into that one. */
  from?: {
    triggerRef: RefObject<HTMLButtonElement | null>;
    open: boolean;
    onClose: () => void;
  };
  /** Under the panel's buttons. */
  children?: ReactNode;
}) {
  const [ownOpen, setOwnOpen] = useState(false);
  const open = from ? from.open : ownOpen;
  const [chosen, setChosen] = useState<PlaceId | null>(null);
  /** Pressed, and not yet in the queue: the ring is there from the start. */
  const [starting, setStarting] = useState(false);
  const ownRef = useRef<HTMLButtonElement>(null);
  const buttonRef = from?.triggerRef ?? ownRef;
  const iconRef = useRef<HTMLSpanElement>(null);

  const place =
    places.find((p) => p.id === chosen) ??
    places.find((p) => p.progress !== null) ??
    places.find((p) => p.id === rememberedPlace()) ??
    places.find((p) => p.action.kind === "start" && !p.action.disabled) ??
    places[0]!;
  const running = places.filter((p) => p.progress !== null);
  const progress = overallProgress(places) ?? (starting ? 0 : null);
  const done = progress === null && places.some((p) => p.saved);

  const shownPlace = open ? place.id : null;
  const onShowRef = useRef(onShow);
  onShowRef.current = onShow;
  useEffect(() => onShowRef.current?.(shownPlace), [shownPlace]);

  /** It leaves as it was (DropSheet), and opens on its own choice again. */
  const close = () => {
    setChosen(null);
    if (from) from.onClose();
    else setOwnOpen(false);
  };

  const toggle = () => {
    if (open) {
      close();
      return;
    }
    setOwnOpen(true);
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches)
      buttonRef.current?.animate(
        [{ scale: 1 }, { scale: 1.06, offset: 0.4 }, { scale: 1 }],
        { duration: 200, easing: EASE_FLUID }
      );
  };

  const press = async (action: PlaceAction) => {
    if (action.confirm && !(await action.confirm())) return;
    if (action.kind === "start") {
      rememberPlace(place.id);
      setStarting(true);
    }
    close();
    buttonRef.current?.focus({ preventScroll: true });
    try {
      await action.run();
    } finally {
      setStarting(false);
    }
  };

  const status = progress !== null ? "active" : done ? "saved" : "none";
  const panel = (
    <DropSheet
      open={open}
      onClose={close}
      label="Download"
      triggerRef={buttonRef}
      foldInto={progress !== null ? (from ? buttonRef : iconRef) : null}
    >
      <h2 className="mb-3.5 text-lg font-semibold text-gray-100 md:hidden">
        Download
      </h2>
      <PlaceChoice options={places} value={place.id} onChange={setChosen} />
      <Collapse
        open={place.qualities.length > 0 || Boolean(place.asking)}
        durationClass="duration-200"
        className="motion-reduce:transition-none"
      >
        {place.asking ? (
          <div className="pt-3" role="status" aria-label="Looking up qualities">
            <div className="h-11 animate-pulse rounded-lg bg-ink-800 motion-reduce:animate-none" />
          </div>
        ) : (
          <QualityChoice
            options={place.qualities}
            value={place.quality}
            onChange={place.onQuality}
          />
        )}
      </Collapse>
      <div className="mt-3.5 flex gap-2">
        {place.other && (
          <button
            type="button"
            onClick={() => void press(place.other!)}
            className={`${button(
              place.other.kind === "stop" ? "danger" : "secondary"
            )} min-h-11 flex-1 ${CARD_FILL}`}
          >
            {place.other.label}
          </button>
        )}
        <button
          type="button"
          disabled={place.action.disabled || starting}
          onClick={() => void press(place.action)}
          className={`${button(
            place.action.kind === "stop"
              ? "danger"
              : place.action.kind === "start"
                ? "primary"
                : "secondary"
          )} min-h-11 flex-1 ${place.action.kind === "start" ? "" : CARD_FILL}`}
        >
          {place.action.label}
        </button>
      </div>
      {children}
    </DropSheet>
  );
  if (from) return panel;
  return (
    <div className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={toggle}
        aria-haspopup="dialog"
        aria-expanded={open}
        // Rolling digits would be read one by one.
        aria-label={
          progress === null
            ? undefined
            : running.length === 1
              ? running[0]!.detail
              : `Downloading ${Math.round(progress * 100)}%`
        }
        data-horde="download-button"
        data-status={status}
        className={`${button("secondary")} inline-flex min-w-31 items-center justify-center gap-2 ${
          status === "none"
            ? ""
            : "border-accent/40! bg-accent/8! text-[rgb(var(--accent-text))]!"
        }`}
      >
        <span ref={iconRef} className="-my-1 inline-flex">
          <DownloadStateIcon progress={progress} done={done} />
        </span>
        {progress !== null ? (
          <span className="tabular-nums">
            <RollingNumber
              value={Math.round(progress * 100)}
              format={percentText}
            />
          </span>
        ) : done ? (
          "Downloaded"
        ) : (
          "Download"
        )}
      </button>
      {panel}
    </div>
  );
}
