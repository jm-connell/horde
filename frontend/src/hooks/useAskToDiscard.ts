import type { CloseLayer } from "../backStack";
import { useConfirm } from "../context/ConfirmContext";

/**
 * What Back and Escape do to a form: close it, but not before asking when
 * something in it was changed.
 */
export function useAskToDiscard(
  changed: boolean,
  close: () => void
): CloseLayer {
  const confirm = useConfirm();
  return () => {
    if (!changed) return close();
    void confirm({
      title: "Discard your changes?",
      body: "What you typed is not saved.",
      confirmLabel: "Discard",
      cancelLabel: "Keep editing",
      danger: true,
    }).then((discard) => {
      if (discard) close();
    });
    return false;
  };
}
