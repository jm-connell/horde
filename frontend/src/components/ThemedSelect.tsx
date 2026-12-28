import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { MenuScroll } from "./MenuFlyout";
import { FlipMenuPanel, useFlipMenu } from "../hooks/useFlipMenu";
import { useListboxKeys } from "../hooks/useListboxKeys";
import { ChevronIcon } from "./icons";

export interface ThemedSelectOption<T extends string = string> {
  value: T;
  label: string;
  /** Optional trailing note (e.g. OpenRouter $/M). Stays visible when the label truncates. */
  hint?: string;
  /** Consecutive options with the same group get a section header. */
  group?: string;
}

export function filterThemedSelectOptions<T extends string>(
  options: ThemedSelectOption<T>[],
  query: string
): ThemedSelectOption<T>[] {
  const q = query.trim().toLowerCase();
  if (!q) return options;
  return options.filter(
    (o) =>
      o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)
  );
}

interface Props<T extends string> {
  value: T;
  options: ThemedSelectOption<T>[];
  onChange: (value: T) => void;
  className?: string;
  buttonClassName?: string;
  listClassName?: string;
  "aria-label"?: string;
  disabled?: boolean;
  size?: "default" | "compact";
  align?: "left" | "right";
  /** Typeable combobox: focus/type opens the filtered list. */
  searchable?: boolean;
  searchPlaceholder?: string;
  /** Shown when `value` is none of the options (a menu that acts, not a choice). */
  placeholder?: string;
  /** Mounted open, for one pick. */
  defaultOpen?: boolean;
}

export default function ThemedSelect<T extends string>({
  value,
  options,
  onChange,
  className = "",
  buttonClassName = "",
  listClassName = "",
  "aria-label": ariaLabel,
  disabled = false,
  size = "default",
  align = "left",
  searchable = false,
  searchPlaceholder = "Search…",
  placeholder,
  defaultOpen = false,
}: Props<T>) {
  const selectedIndex = options.findIndex((o) => o.value === value);
  const selected =
    options[selectedIndex] ?? (placeholder ? undefined : options[0]);
  const [open, setOpen] = useState(defaultOpen);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(selectedIndex);
  const inputRef = useRef<HTMLInputElement>(null);
  const compact = size === "compact";
  const { flip, anchorRef } = useFlipMenu(open, compact ? 200 : 320);
  const visible = useMemo(
    () => (searchable ? filterThemedSelectOptions(options, query) : options),
    [searchable, options, query]
  );
  // These act on a pick (change every waiting download, close the picker), so
  // the keys must not pick on their way to an option.
  const acts = Boolean(placeholder) || defaultOpen;
  // A plain select's highlight is its value (moving it selects); the others
  // move a highlight of their own and pick it with Enter.
  const ownHighlight = searchable || acts;
  const highlightIndex = ownHighlight ? activeIndex : selectedIndex;
  const labels = useMemo(() => options.map((o) => o.label), [options]);
  const { listId, optionId, onKeyDown } = useListboxKeys({
    count: visible.length,
    activeIndex: highlightIndex,
    onActiveIndexChange: (i) => {
      if (ownHighlight) setActiveIndex(i);
      else onChange(options[i].value);
    },
    editable: searchable,
    labels,
  });
  // Show the highlighted option when the list mounts (a render after `open`
  // flips, once the panel is placed) and whenever the highlight moves.
  const revealHighlight = useCallback(
    (list: HTMLUListElement | null) => {
      if (!list || highlightIndex < 0) return;
      document
        .getElementById(optionId(highlightIndex))
        ?.scrollIntoView({ block: "nearest" });
    },
    [highlightIndex, optionId]
  );

  const close = () => {
    setOpen(false);
    setQuery("");
  };

  useEffect(() => {
    if (acts) {
      // Reset on closing: a letter typed on the closed menu opens it at its match.
      if (!open) setActiveIndex(selectedIndex);
      return;
    }
    if (!open) return;
    const selectedIdx = visible.findIndex((o) => o.value === value);
    setActiveIndex(selectedIdx >= 0 ? selectedIdx : 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-seed the highlight when the menu opens or the query changes, not when value/options change underneath it
  }, [open, query]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (anchorRef.current?.contains(t)) return;
      if (t instanceof Element && t.closest("[data-horde='flip-menu']")) return;
      close();
    };
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, anchorRef]);

  const pick = (next: T) => {
    onChange(next);
    close();
  };

  const listClass = listClassName || (compact ? "max-h-56" : "max-h-64");

  const optionList = (
    <ul ref={revealHighlight} id={listId} role="listbox">
      {visible.length === 0 ? (
        <li
          role="option"
          aria-disabled="true"
          aria-selected="false"
          className="px-3 py-2 text-sm text-muted"
        >
          No matching models
        </li>
      ) : (
        visible.map((opt, i) => {
          const active = opt.value === value;
          const highlighted = ownHighlight && i === activeIndex;
          const showGroup = Boolean(
            opt.group && opt.group !== visible[i - 1]?.group
          );
          const optId = optionId(i);
          return (
            <Fragment key={opt.value}>
              {showGroup ? (
                <li
                  role="presentation"
                  className="sticky top-0 z-1 border-b border-ink-800 bg-ink-900 px-3 py-1.5 text-[10px] font-medium uppercase tracking-wider text-muted"
                >
                  {opt.group}
                </li>
              ) : null}
              <li
                role="option"
                aria-selected={active}
                id={optId}
                // Clear of the sticky group header when scrolled into view.
                className={opt.group ? "scroll-mt-7" : undefined}
              >
                <button
                  type="button"
                  className={`flex w-full items-start gap-3 px-3 py-2 text-left transition-colors ${
                    compact ? "text-xs" : "text-sm"
                  } ${
                    active
                      ? "bg-accent/15 text-accent"
                      : highlighted
                        ? "bg-ink-800 text-gray-100"
                        : "text-gray-200 hover:bg-ink-800 hover:text-gray-100"
                  }`}
                  onMouseEnter={() => ownHighlight && setActiveIndex(i)}
                  onClick={() => pick(opt.value)}
                >
                  <span className="min-w-0 flex-1 whitespace-normal">
                    {opt.label}
                  </span>
                  {opt.hint ? (
                    <span
                      className={`shrink-0 tabular-nums ${
                        active ? "text-accent/80" : "text-muted"
                      } ${compact ? "text-[10px]" : "text-xs"}`}
                      title="USD per 1M tokens"
                    >
                      {opt.hint}
                    </span>
                  ) : null}
                </button>
              </li>
            </Fragment>
          );
        })
      )}
    </ul>
  );

  const onTriggerKeyDown = (e: ReactKeyboardEvent<HTMLElement>) => {
    if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      // Opening used the arrow: the player must not also change the volume.
      e.stopPropagation();
      setOpen(true);
    } else if (onKeyDown(e)) {
      // Home, End or a typed letter on a closed select opens it at the new value.
      if (!open) setOpen(true);
    } else if (e.key === "Enter" || (!searchable && e.key === " ")) {
      e.preventDefault();
      if (!open) setOpen(true);
      else if (ownHighlight && visible[activeIndex])
        pick(visible[activeIndex].value);
      else if (!searchable) setOpen(false);
    }
  };

  return (
    <div ref={anchorRef} className={`relative inline-block ${className}`}>
      {searchable ? (
        <div
          className={`ui-panel ui-menu ui-interactive inline-flex max-w-full items-center border border-ink-700 bg-ink-900 text-left outline-hidden focus-within:border-accent ${
            compact
              ? "gap-1 rounded-sm px-1.5 py-0.5"
              : "gap-2 rounded-lg px-3 py-2"
          } ${disabled ? "cursor-not-allowed opacity-50" : ""} ${buttonClassName}`}
          // Pointer helper: clicking anywhere on the control focuses the search field.
          role="presentation"
          onMouseDown={(e) => {
            if (disabled) return;
            if (e.target === inputRef.current) return;
            e.preventDefault();
            inputRef.current?.focus();
            setOpen(true);
          }}
        >
          <input
            ref={inputRef}
            type="text"
            disabled={disabled}
            role="combobox"
            aria-label={ariaLabel}
            aria-expanded={open}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={
              open && visible[activeIndex] ? optionId(activeIndex) : undefined
            }
            autoComplete="off"
            spellCheck={false}
            value={query}
            placeholder={
              query ? searchPlaceholder : (selected?.label ?? searchPlaceholder)
            }
            onFocus={() => !disabled && setOpen(true)}
            onChange={(e) => {
              setQuery(e.target.value);
              if (!open) setOpen(true);
            }}
            onKeyDown={onTriggerKeyDown}
            className={`min-w-0 flex-1 bg-transparent outline-hidden placeholder:text-gray-400 ${
              compact ? "text-xs text-gray-400" : "text-sm text-gray-100"
            }`}
          />
          {!query && selected?.hint ? (
            <span
              className="shrink-0 text-xs tabular-nums text-muted"
              title="USD per 1M tokens"
            >
              {selected.hint}
            </span>
          ) : null}
          <ChevronIcon className="text-muted" />
        </div>
      ) : (
        <button
          type="button"
          disabled={disabled}
          // A button cannot say which option is highlighted; a combobox can.
          role={acts ? "combobox" : undefined}
          aria-activedescendant={
            acts && open && visible[activeIndex]
              ? optionId(activeIndex)
              : undefined
          }
          // WCAG 2.5.3: the name must contain the visible text (the current value).
          aria-label={
            ariaLabel && selected
              ? `${ariaLabel}: ${selected.label}`
              : ariaLabel
          }
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => !disabled && setOpen((v) => !v)}
          onKeyDown={onTriggerKeyDown}
          className={`ui-panel ui-menu ui-interactive inline-flex max-w-full items-center border border-ink-700 bg-ink-900 text-left outline-hidden hover:border-accent focus:border-accent disabled:cursor-not-allowed disabled:opacity-50 ${
            compact
              ? "gap-1 rounded-sm px-1.5 py-0.5 text-xs text-gray-400"
              : "gap-2 rounded-lg px-3 py-2 text-sm text-gray-100"
          } ${buttonClassName}`}
        >
          <span className="min-w-0 truncate">
            {selected?.label ?? placeholder ?? value}
          </span>
          {selected?.hint ? (
            <span
              className="shrink-0 text-xs tabular-nums text-muted"
              title="USD per 1M tokens"
            >
              {selected.hint}
            </span>
          ) : null}
          <ChevronIcon className="text-muted" />
        </button>
      )}
      <FlipMenuPanel open={open} flip={flip} align={align}>
        <MenuScroll
          className={listClass}
          revision={`${visible.length}:${query}`}
        >
          {optionList}
        </MenuScroll>
      </FlipMenuPanel>
    </div>
  );
}
