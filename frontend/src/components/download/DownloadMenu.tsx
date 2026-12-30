import {
  useEffect,
  useRef,
  useState,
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
} from "./places";

/** Under an outlined button's own colors, as the cards have: it is on glass. */
const CARD_FILL = "bg-linear-to-r from-ink-800/50 to-ink-800/50";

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
        open={place.qualities.length > 0}
        durationClass="duration-200"
        className="motion-reduce:transition-none"
      >
        <div
          role="group"
          aria-label="Quality"
          className="grid grid-cols-3 gap-2 pt-3 md:grid-cols-6"
        >
          {place.qualities.map((q) => (
            <button
              key={q.preset}
              type="button"
              aria-pressed={q.preset === place.quality}
              onClick={() => place.onQuality?.(q.preset)}
              className={`min-h-13 rounded-lg border bg-ink-800/50 px-1 py-1.5 text-sm transition-colors duration-150 ${
                q.preset === place.quality
                  ? "border-accent bg-linear-to-r from-accent/12 to-accent/12 text-accent"
                  : "border-ink-600 text-gray-200 hover:border-gray-500"
              }`}
            >
              {q.label}
              {q.size && (
                <span
                  className={`block text-xs ${
                    q.preset === place.quality ? "text-accent" : "text-gray-300"
                  }`}
                >
                  {q.size}
                </span>
              )}
            </button>
          ))}
        </div>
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
