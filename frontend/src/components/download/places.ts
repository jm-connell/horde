import type { ReactNode } from "react";
import { getItem, setItem } from "../../storage";

/** Where a download ends up: the server's library, or the device in use. */
export type PlaceId = "library" | "device";

export interface QualityOption {
  preset: string;
  label: string;
  /** "240 MB", when known. */
  size?: string;
}

export interface PlaceAction {
  label: string;
  /** `start` begins a download (the panel folds into the button's ring). */
  kind: "start" | "stop" | "plain";
  /** Asked before the panel closes; false keeps it open. */
  confirm?: () => Promise<boolean>;
  run: () => void | Promise<void>;
  disabled?: boolean;
}

/** One place the panel offers, with what is there now and what can be done. */
export interface DownloadPlace {
  id: PlaceId;
  name: string;
  icon: ReactNode;
  /** The line under the name: what it means, or how far it is. */
  detail: string;
  /** 0 to 1 while a download to it runs, waits or is paused; else null. */
  progress: number | null;
  /** The video is there because of a download (not: it always was). */
  saved: boolean;
  failed?: boolean;
  /** Empty when there is nothing to choose. */
  qualities: QualityOption[];
  /** They are being looked up: the panel keeps a row free for them. */
  asking?: boolean;
  quality: string | null;
  onQuality?: (preset: string) => void;
  action: PlaceAction;
  /** A second, quieter choice (cancel, beside resume). */
  other?: PlaceAction;
}

/** How far everything running has come together, 0 to 1; null: nothing runs. */
export function overallProgress(places: DownloadPlace[]): number | null {
  const running = places.filter((p) => p.progress !== null);
  if (running.length === 0) return null;
  return running.reduce((sum, p) => sum + p.progress!, 0) / running.length;
}

const KEY = "horde.downloadPlace";

/** Where this device last downloaded to, which the panel opens on. */
export function rememberedPlace(): PlaceId | null {
  const value = getItem(KEY);
  return value === "library" || value === "device" ? value : null;
}

export function rememberPlace(place: PlaceId): void {
  setItem(KEY, place);
}
