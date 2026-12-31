import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DEVICE_ACCOUNTS_STORE,
  ITEMS_STORE,
  PENDING_PROGRESS_STORE,
  RESUME_POSITIONS_STORE,
  readViewer,
  upgradeDb,
  writeViewer,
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

describe("the note of who uses the device", () => {
  const jon = { id: 1, username: "jon", limits: null };
  const kid = { id: 2, username: "kid", limits: [{ url: null, name: "Kiln" }] };

  /** Cache Storage with room for more, or none. */
  function fakeCaches() {
    const device = { full: false };
    const kept = new Map<string, string>();
    const cache = {
      match: async (url: string) =>
        kept.has(url) ? new Response(kept.get(url)) : undefined,
      put: async (url: string, response: Response) => {
        if (device.full) throw new DOMException("full", "QuotaExceededError");
        kept.set(url, await response.text());
      },
      delete: async (url: string) => kept.delete(url),
    };
    vi.stubGlobal("caches", { open: async () => cache });
    return device;
  }
  afterEach(() => vi.unstubAllGlobals());

  it("stays on a full device, for the account it names", async () => {
    const device = fakeCaches();
    await writeViewer(jon);
    device.full = true;
    await writeViewer(jon);
    expect(await readViewer()).toEqual(jon);
  });

  it("names nobody rather than the account before on a full device", async () => {
    const device = fakeCaches();
    await writeViewer(jon);
    device.full = true;
    await expect(writeViewer(kid)).rejects.toThrow("full");
    expect(await readViewer()).toBeUndefined();
    device.full = false;
    await writeViewer(kid);
    expect(await readViewer()).toEqual(kid);
  });
});
