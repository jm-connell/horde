import { useConfirm } from "../../context/ConfirmContext";
import { deviceName } from "../../deviceName";
import { useOfflineDownloads, useOfflineItem } from "../../offline/hooks";
import { offlineManager } from "../../offline/manager";
import { DevicePlaceIcon } from "../downloadIcons";
import type { DownloadPlace, PlaceAction } from "./places";

/** What "this device" keeps: a video inside Horde, or a file in its folders. */
export function deviceDetail(inApp: boolean): string {
  return inApp ? "Offline · In-app" : "Saves a video file";
}

/**
 * The device's own copy of a video (`offline/manager`), as the panel shows it.
 * `item` is false when it has none, and `supported` when it cannot keep one:
 * over plain http the browser has no such storage, and a file is saved instead.
 */
export function useDeviceCopy(
  videoId: number,
  /** How much of the way was done before the device began saving it (0 to 1). */
  before = 0
) {
  const { item, progress: saved } = useOfflineItem(videoId);
  const progress = before + (1 - before) * saved;
  const supported = !useOfflineDownloads().unsupported;
  const confirm = useConfirm();
  const name = deviceName();

  const remove: PlaceAction = {
    label: `Remove from ${name.toLowerCase()}`,
    kind: "stop",
    confirm: () =>
      confirm({
        title: "Remove download?",
        body: "This video will no longer be available offline on this device.",
        confirmLabel: "Remove",
        cancelLabel: "Keep",
        danger: true,
      }),
    run: () => offlineManager.remove(videoId),
  };
  const cancel: PlaceAction = {
    label: "Cancel download",
    kind: "stop",
    run: () => offlineManager.remove(videoId),
  };

  let copy: Pick<
    DownloadPlace,
    "detail" | "progress" | "saved" | "failed" | "action" | "other"
  > | null = null;
  if (item) {
    const pct = `${Math.round(progress * 100)}%`;
    if (item.status === "complete")
      copy = {
        detail: "Ready offline",
        progress: null,
        saved: true,
        action: remove,
      };
    else if (item.status === "paused")
      copy = {
        detail: `Paused at ${pct}`,
        progress,
        saved: false,
        other: cancel,
        action: {
          label: "Resume",
          kind: "plain",
          run: () => offlineManager.resume(videoId),
        },
      };
    else if (item.status !== "error")
      copy = {
        detail: item.status === "queued" ? "Waiting" : `Saving ${pct}`,
        progress,
        saved: false,
        action: cancel,
      };
  }
  return {
    /** Null when there is no copy, or it failed: offer to download. */
    copy,
    failed: item?.status === "error",
    supported,
    base: {
      id: "device" as const,
      name,
      icon: <DevicePlaceIcon computer={name === "This computer"} />,
    },
  };
}
