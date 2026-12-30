import { useCallback } from "react";
import { useToast } from "../context/ToastContext";

/** Copies a link and says so; where that cannot be done, shows it instead. */
export function useCopyLink(): (link: string) => Promise<void> {
  const { showToast, showError } = useToast();
  return useCallback(
    async (link) => {
      try {
        await navigator.clipboard.writeText(link);
        showToast("Link copied", { key: "copy-link" });
      } catch {
        // Over plain http there is no clipboard to write to.
        showError(
          `Could not copy; select the link and copy it yourself: ${link}`,
          {
            key: "copy-link",
            persistent: true,
          }
        );
      }
    },
    [showToast, showError]
  );
}
