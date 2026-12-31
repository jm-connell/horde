import Collapse from "../../components/Collapse";
import { ChevronIcon } from "../../components/icons";
import { CHIP, CHIP_ACTIVE, PANEL_BTN } from "./constants";
import { useShownSection } from "./context";

export function Toggle({
  checked,
  onChange,
  disabled = false,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  /** Accessible name when the toggle is not wrapped in a <label>. */
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-label={label}
      aria-checked={checked}
      aria-disabled={disabled || undefined}
      disabled={disabled}
      onClick={onChange}
      className={`ui-interactive flex h-6 w-11 shrink-0 items-center rounded-full px-0.5 transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
        checked ? "bg-accent" : "bg-ink-700"
      }`}
    >
      <span
        className={`block h-5 w-5 rounded-full bg-white transition-transform ${
          checked ? "translate-x-5" : "translate-x-0"
        }`}
      />
    </button>
  );
}

export function SettingRow({
  title,
  description,
  control,
  hidden = false,
  anchor,
}: {
  title: string;
  description?: string;
  control: React.ReactNode;
  hidden?: boolean;
  /** `data-setting` id that `?find=` links (and Ask) jump to. */
  anchor?: string;
}) {
  if (hidden) return null;
  return (
    <label
      data-setting={anchor}
      className="flex items-center justify-between gap-4"
    >
      <span>
        <span className="block text-sm font-medium text-gray-200">{title}</span>
        {description && (
          <span className="block text-xs text-muted">{description}</span>
        )}
      </span>
      {control}
    </label>
  );
}

export function ProcessActionRow({
  label,
  description,
  busy,
  disabled,
  onClick,
  heavy = false,
}: {
  label: string;
  description?: string;
  busy: boolean;
  disabled: boolean;
  onClick: () => void;
  heavy?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3 first:pt-0 last:pb-0">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-gray-200">
          {label}
          {heavy && (
            <span className="ml-2 rounded-full border border-warning/40 bg-warning/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-warning align-middle">
              Heavy
            </span>
          )}
        </p>
        {description && (
          <p className="mt-0.5 text-xs text-muted">{description}</p>
        )}
      </div>
      <button
        type="button"
        disabled={disabled}
        onClick={onClick}
        className={`${PANEL_BTN} shrink-0`}
      >
        {busy ? "Queuing…" : "Queue"}
      </button>
    </div>
  );
}

/** Seldom needed controls under a button that unfolds them. */
export function Fold({
  label,
  open,
  onToggle,
  children,
}: {
  label: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="mb-2 inline-flex items-center gap-1 text-xs font-medium uppercase tracking-wider text-muted hover:text-gray-300"
      >
        <ChevronIcon
          className={`h-3 w-3 shrink-0 transition-transform duration-200 ease-fluid ${
            open ? "" : "-rotate-90"
          }`}
        />
        {label}
      </button>
      <Collapse open={open}>{children}</Collapse>
    </>
  );
}

export function Section({
  title,
  description,
  action,
  children,
  first = false,
  hidden = false,
  anchor,
}: {
  title?: string;
  description?: string;
  /** A section that is a single setting puts its control beside the title. */
  action?: React.ReactNode;
  children?: React.ReactNode;
  first?: boolean;
  hidden?: boolean;
  /** `data-setting` id that `?find=` links (and Ask) jump to. */
  anchor?: string;
}) {
  useShownSection(!hidden);
  if (hidden) return null;
  const heading = title ? (
    <h2
      className={`text-xs font-semibold uppercase tracking-wider text-gray-400 ${
        action ? "" : description ? "mb-1" : "mb-3"
      }`}
    >
      {title}
    </h2>
  ) : null;
  return (
    <div
      data-setting={anchor}
      className={first ? undefined : "border-t border-ink-700 pt-6"}
    >
      {action ? (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          {heading}
          {action}
        </div>
      ) : (
        heading
      )}
      {description && (
        // Clear of the action's bottom edge (a Reset button is taller than
        // the title): without it the text starts on the button's border.
        <p
          className={`mb-3 text-xs text-muted ${
            action ? "mt-2" : title ? "" : "mt-0"
          }`}
        >
          {description}
        </p>
      )}
      {children && (
        <div className={action && !description ? "mt-3" : undefined}>
          {children}
        </div>
      )}
    </div>
  );
}

export function Chip({
  active,
  onClick,
  onPointerDown,
  children,
  className = "",
  title,
  "aria-label": ariaLabel,
}: {
  active: boolean;
  onClick?: () => void;
  onPointerDown?: () => void;
  children: React.ReactNode;
  className?: string;
  title?: string;
  "aria-label"?: string;
}) {
  return (
    <button
      type="button"
      title={title}
      aria-label={ariaLabel}
      aria-pressed={active}
      // A chip that acts on the press has no press by keyboard: a click without
      // a pointer stands for it.
      onClick={
        onPointerDown
          ? (e) => {
              if (e.detail === 0) onPointerDown();
            }
          : onClick
      }
      onPointerDown={
        onPointerDown
          ? (e) => {
              e.preventDefault();
              onPointerDown();
            }
          : undefined
      }
      className={`${active ? CHIP_ACTIVE : CHIP} ${className}`}
    >
      {children}
    </button>
  );
}
