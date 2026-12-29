import { getJson, setJson } from "../storage";

/**
 * The "to this device" downloads asked for on this device, and by whom. Every
 * open Horde page hears when one finishes, on other devices and for other
 * accounts too; only the device that asked saves the video, and only while the
 * account that asked is signed in.
 */
const KEY = "horde.deviceJobs";

interface Asked {
  job: number;
  user: number;
}

const isAsked = (value: unknown): value is Asked[] =>
  Array.isArray(value) &&
  value.every(
    (v: Partial<Asked> | null) =>
      typeof v?.job === "number" && typeof v.user === "number"
  );
/** For this visit only, where the browser keeps nothing (blocked site data). */
let unsaved: Asked[] = [];

const read = (): Asked[] => [...getJson(KEY, isAsked, []), ...unsaved];
const listeners = new Set<() => void>();
const write = (all: Asked[]) => {
  unsaved = setJson(KEY, all) ? [] : all;
  listeners.forEach((listener) => listener());
};

/** Hear when this page asks for one, or is done with one. */
export function subscribeAskedHere(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function askHere(jobIds: number[], user: number): void {
  if (jobIds.length === 0) return;
  const known = read();
  const added = jobIds.filter(
    (job) => !known.some((a) => a.job === job && a.user === user)
  );
  write([...known, ...added.map((job) => ({ job, user }))]);
}

/** What this account still waits for here. */
export function askedHere(user: number): number[] {
  return read()
    .filter((a) => a.user === user)
    .map((a) => a.job);
}

/** Done with this one, saved or gone. False when another tab was first. */
export function settleHere(job: number, user: number): boolean {
  const known = read();
  const left = known.filter((a) => a.job !== job || a.user !== user);
  if (left.length === known.length) return false;
  write(left);
  return true;
}
