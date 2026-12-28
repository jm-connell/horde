import { getJson, setJson } from "../storage";

/**
 * The "to this device" downloads asked for on this device. Every open Horde
 * page hears when one finishes, on other devices and for other accounts too;
 * only the device that asked saves the video.
 */
const KEY = "horde.deviceJobs";

const isIds = (value: unknown): value is number[] =>
  Array.isArray(value) && value.every((id) => typeof id === "number");
const read = () => getJson(KEY, isIds, []);

/** For this visit only, where the browser keeps nothing (blocked site data). */
const unsaved = new Set<number>();

export function askedHere(jobIds: number[]): void {
  if (jobIds.length === 0) return;
  if (!setJson(KEY, [...new Set([...read(), ...jobIds])])) {
    jobIds.forEach((id) => unsaved.add(id));
  }
}

/** Whether to save this finished download here: true once, in one tab. */
export function takeAskedHere(jobId: number): boolean {
  if (unsaved.delete(jobId)) return true;
  const ids = read();
  if (!ids.includes(jobId)) return false;
  setJson(
    KEY,
    ids.filter((id) => id !== jobId)
  );
  return true;
}
