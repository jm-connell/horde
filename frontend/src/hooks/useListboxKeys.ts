import { useCallback, useId, useRef, type KeyboardEvent } from "react";

/** Pause after which typed letters start a new search, as in a native select. */
const TYPEAHEAD_RESET_MS = 500;

/**
 * Where a key moves the highlight in a list of `count` options, or null when
 * the list does not handle it. The arrows stop at the ends, as in a native
 * select. In an editable combobox Home and End move the text caret instead.
 */
export function listboxKeyTarget(
  key: string,
  index: number,
  count: number,
  editable: boolean
): number | null {
  if (count === 0) return null;
  const last = count - 1;
  switch (key) {
    case "ArrowDown":
      return Math.min(index + 1, last);
    case "ArrowUp":
      return Math.min(Math.max(index - 1, 0), last);
    case "Home":
      return editable ? null : 0;
    case "End":
      return editable ? null : last;
    default:
      return null;
  }
}

/**
 * The option type-to-select lands on: the first label from `from` on that
 * starts with `typed`, wrapping past the end. One letter, or the same letter
 * typed again, looks from the option after `from`, so repeating it steps
 * through the options that start with it. -1 when nothing matches.
 */
export function typeaheadIndex(
  labels: readonly string[],
  typed: string,
  from: number
): number {
  const text = typed.toLowerCase();
  const repeated = [...text].every((c) => c === text[0]);
  const prefix = repeated ? text.slice(0, 1) : text;
  if (!prefix || labels.length === 0) return -1;
  const start = repeated ? from + 1 : Math.max(from, 0);
  for (let step = 0; step < labels.length; step += 1) {
    const i = (start + step) % labels.length;
    if (labels[i].toLowerCase().startsWith(prefix)) return i;
  }
  return -1;
}

export interface ListboxKeysOptions {
  /** Options the keys move over, in display order, each rendered with `optionId(i)`. */
  count: number;
  /** The highlighted option; -1 for none. */
  activeIndex: number;
  /** Move the highlight. The caller decides whether that also selects. */
  onActiveIndexChange: (index: number) => void;
  /** The keys reach a text field, so Home, End and letters edit its text. */
  editable?: boolean;
  /** Option labels in display order, for type-to-select (lists that are not editable). */
  labels?: readonly string[];
}

/**
 * Keyboard movement shared by Horde's listboxes and comboboxes: the arrows,
 * Home and End, and type-to-select. The highlighted option is scrolled into
 * view. Opening, closing, Enter and Escape stay with each widget.
 */
export function useListboxKeys({
  count,
  activeIndex,
  onActiveIndexChange,
  editable = false,
  labels,
}: ListboxKeysOptions) {
  const listId = useId();
  const typed = useRef({ text: "", at: 0 });
  const optionId = useCallback(
    (index: number) => `${listId}-opt-${index}`,
    [listId]
  );

  /** The list used the key, so the page-wide shortcuts (the player's) must not. */
  const consume = (event: KeyboardEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();
  };

  const moveTo = (index: number) => {
    // An arrow at either end stays put: a plain select must not re-apply its value.
    if (index !== activeIndex) onActiveIndexChange(index);
    // Options are rendered with their ids already, so this needs no re-render.
    document
      .getElementById(optionId(index))
      ?.scrollIntoView({ block: "nearest" });
  };

  /** Handles the key when it moves the highlight; returns whether it did. */
  const onKeyDown = (event: KeyboardEvent<HTMLElement>): boolean => {
    // Keys composing text (IME) and modified keys (browser and OS shortcuts) pass.
    if (event.nativeEvent.isComposing) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) return false;
    const target = listboxKeyTarget(event.key, activeIndex, count, editable);
    if (target !== null) {
      consume(event);
      typed.current = { text: "", at: 0 };
      moveTo(target);
      return true;
    }
    if (editable || !labels || event.key.length !== 1) return false;
    const fresh = event.timeStamp - typed.current.at > TYPEAHEAD_RESET_MS;
    // A space belongs to a label being typed; on its own it is the widget's.
    if (event.key === " " && (fresh || !typed.current.text)) return false;
    const text = (fresh ? "" : typed.current.text) + event.key;
    typed.current = { text, at: event.timeStamp };
    consume(event);
    // Even without a match the letter is the list's, as in a native select.
    const index = typeaheadIndex(labels, text, activeIndex);
    if (index >= 0) moveTo(index);
    return true;
  };

  return { listId, optionId, onKeyDown };
}
