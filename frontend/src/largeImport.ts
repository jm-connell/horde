import type { ConfirmOptions } from "./components/ConfirmDialog";

/** Queueing more videos than this at once is asked about first. */
export const LARGE_IMPORT = 100;

export function largeImportConfirm(count: number): ConfirmOptions {
  const videos = `${count.toLocaleString("en-US")} videos`;
  return {
    title: `Download ${videos}?`,
    body: "Each one becomes its own download, except those already in your library. This can take a long time and a lot of disk space.",
    confirmLabel: `Download ${videos}`,
  };
}
