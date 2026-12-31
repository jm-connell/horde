import { useSyncExternalStore } from "react";
import { deviceAccounts, type AccountRegistry } from "./accounts";
import { connectivity, type ConnectivityState } from "./connectivity";
import { bytesDone, type OfflineItem } from "./db";
import { askedHere, subscribeAskedHere } from "./deviceJobs";
import { offlineManager, type OfflineSnapshot } from "./manager";
import { deviceResume } from "./resume";

export function useConnectivity(): ConnectivityState {
  return useSyncExternalStore(connectivity.subscribe, connectivity.getState);
}

/** True while the app is in offline mode (only downloaded videos shown). */
export function useOfflineMode(): boolean {
  return useConnectivity().status === "offline";
}

export function useOfflineDownloads(): OfflineSnapshot {
  return useSyncExternalStore(
    offlineManager.subscribe,
    offlineManager.getSnapshot
  );
}

export interface OfflineItemView {
  item: OfflineItem | undefined;
  /** 0..1 */
  progress: number;
  bytes: number;
}

export function itemProgress(
  item: OfflineItem | undefined,
  liveBytes: ReadonlyMap<number, number>
): OfflineItemView {
  if (!item) return { item, progress: 0, bytes: 0 };
  const bytes = Math.max(bytesDone(item), liveBytes.get(item.videoId) ?? 0);
  const progress =
    item.status === "complete"
      ? 1
      : item.totalBytes
        ? bytes / item.totalBytes
        : 0;
  return { item, progress, bytes };
}

export function useOfflineItem(
  videoId: number | null | undefined
): OfflineItemView {
  const snap = useOfflineDownloads();
  const item = videoId == null ? undefined : snap.byId.get(videoId);
  return itemProgress(item, snap.liveBytes);
}

/** Whether this account still waits for a download to this device. */
export function useAskedHere(jobId: number, user: number | undefined): boolean {
  return useSyncExternalStore(
    subscribeAskedHere,
    () => user !== undefined && askedHere(user).includes(jobId)
  );
}

/** The signed-in account's place (seconds) in each video saved on this device. */
export function useOfflineResumePositions(): ReadonlyMap<number, number> {
  return useSyncExternalStore(deviceResume.subscribe, deviceResume.getSnapshot);
}

/** The accounts that have signed in on this device (who shares their downloads). */
export function useDeviceAccounts(): AccountRegistry {
  return useSyncExternalStore(
    deviceAccounts.subscribe,
    deviceAccounts.getAccounts
  );
}
