import { describe, expect, it } from "vitest";
import {
  DEVICE_ACCOUNTS_STORE,
  ITEMS_STORE,
  PENDING_PROGRESS_STORE,
  RESUME_POSITIONS_STORE,
  upgradeDb,
} from "./db";

/** The few IDBDatabase calls `upgradeDb` makes, recorded. */
function fakeDb(existing: string[]) {
  const stores = new Set(existing);
  const created: { name: string; keyPath: unknown }[] = [];
  const deleted: string[] = [];
  const db = {
    objectStoreNames: { contains: (name: string) => stores.has(name) },
    createObjectStore: (name: string, options?: { keyPath?: unknown }) => {
      stores.add(name);
      created.push({ name, keyPath: options?.keyPath });
    },
    deleteObjectStore: (name: string) => {
      stores.delete(name);
      deleted.push(name);
    },
  } as unknown as IDBDatabase;
  return { db, stores, created, deleted };
}

describe("upgradeDb", () => {
  it("adds only the accounts store going from version 3, keeping saved videos as they are", () => {
    const { db, created, deleted } = fakeDb([
      ITEMS_STORE,
      PENDING_PROGRESS_STORE,
      RESUME_POSITIONS_STORE,
    ]);
    upgradeDb(db, 3, null);
    expect(created).toEqual([
      { name: DEVICE_ACCOUNTS_STORE, keyPath: "userId" },
    ]);
    expect(deleted).toEqual([]);
  });

  it("creates every store in a new database, with a row per account where accounts differ", () => {
    const { db, created } = fakeDb([]);
    upgradeDb(db, 0, null);
    const keyPaths = Object.fromEntries(
      created.map((store) => [store.name, store.keyPath])
    );
    expect(keyPaths).toEqual({
      [ITEMS_STORE]: "videoId",
      // Two accounts' queued saves or places in the same video are two rows:
      // keyed by the video alone, one would overwrite the other.
      [PENDING_PROGRESS_STORE]: ["owner", "videoId"],
      [RESUME_POSITIONS_STORE]: ["owner", "videoId"],
      [DEVICE_ACCOUNTS_STORE]: "userId",
    });
  });
});
