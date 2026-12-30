import { describe, expect, it } from "vitest";
import {
  checkVerifier,
  createVerifier,
  DeviceAccounts,
  hiddenGroups,
  isVisible,
  mayWatch,
  type AccountRegistry,
  type AccountStore,
} from "./accounts";
import type { DeviceAccount, OfflineItem, Viewer } from "./db";
import type { AuthUser } from "../types";

// Real PBKDF2 at the production cost takes a noticeable fraction of a second.
const FAST = 1000;

function account(
  userId: number,
  username: string,
  shareDownloads: boolean,
  extra: Partial<DeviceAccount> = {}
): DeviceAccount {
  return {
    userId,
    username,
    shareDownloads,
    isAdmin: false,
    permissions: ["offline_download"],
    ...extra,
  };
}

function registry(...accounts: DeviceAccount[]): AccountRegistry {
  return new Map(accounts.map((a) => [a.userId, a]));
}

function saved(videoId: number, owner?: number, ownerName?: string) {
  return { videoId, owner, ownerName } as OfflineItem;
}

function savedFrom(channel: string | null, owner?: number) {
  return { owner, video: { channel, channel_url: null } } as OfflineItem;
}

const JON = 1;
const KID = 2;

describe("isVisible", () => {
  const accounts = registry(
    account(JON, "jon", false),
    account(KID, "kid", true)
  );

  it("always shows an account its own downloads", () => {
    expect(isVisible(saved(1, JON), JON, accounts)).toBe(true);
  });

  it("shows videos saved before owners were recorded to everyone", () => {
    expect(isVisible(saved(1), KID, accounts)).toBe(true);
    expect(isVisible(saved(1), null, accounts)).toBe(true);
  });

  it("shows another account's downloads only if it shares", () => {
    expect(isVisible(saved(1, KID), JON, accounts)).toBe(true);
    expect(isVisible(saved(1, JON), KID, accounts)).toBe(false);
    expect(isVisible(saved(1, JON), null, accounts)).toBe(false);
  });

  it("shows downloads of an owner this device has no record of", () => {
    expect(isVisible(saved(1, 99), KID, accounts)).toBe(true);
  });
});

describe("mayWatch", () => {
  const accounts = registry(
    account(JON, "jon", true, { isAdmin: true }),
    account(KID, "kid", true, {
      allowedChannels: [{ url: null, name: "Kiln" }],
    })
  );
  const kid: Viewer = {
    id: KID,
    username: "kid",
    limits: [{ url: null, name: "Kiln" }],
  };
  const jon: Viewer = { id: JON, username: "jon", limits: null };

  it("keeps a limited account to its channels, whoever saved the video", () => {
    expect(mayWatch(savedFrom("Kiln", JON), kid, accounts)).toBe(true);
    expect(mayWatch(savedFrom("Northwind", JON), kid, accounts)).toBe(false);
    expect(mayWatch(savedFrom("Northwind", KID), kid, accounts)).toBe(false);
    // Saved before owners were recorded, and one with no known channel.
    expect(mayWatch(savedFrom("Northwind"), kid, accounts)).toBe(false);
    expect(mayWatch(savedFrom(null, KID), kid, accounts)).toBe(false);
  });

  it("keeps private downloads private within the limits", () => {
    const hidden = registry(account(JON, "jon", false));
    expect(mayWatch(savedFrom("Kiln", JON), kid, hidden)).toBe(false);
  });

  it("leaves an account without limits everything", () => {
    expect(mayWatch(savedFrom("Northwind", KID), jon, accounts)).toBe(true);
    expect(mayWatch(savedFrom(null), jon, accounts)).toBe(true);
  });

  it("hands nothing out while nobody is signed in", () => {
    expect(mayWatch(savedFrom("Kiln", JON), null, accounts)).toBe(false);
  });

  it("allows nothing with limits on the device and nobody noted", () => {
    const item = savedFrom("Kiln", JON);
    expect(mayWatch(item, undefined, accounts)).toBe(false);
    // An older version's record of an account that may have limits.
    const older = registry(account(KID, "kid", true));
    expect(mayWatch(item, undefined, older)).toBe(false);
    const none = registry(
      account(JON, "jon", true, { isAdmin: true }),
      account(KID, "kid", true, { allowedChannels: null })
    );
    expect(mayWatch(item, undefined, none)).toBe(true);
  });
});

describe("hiddenGroups", () => {
  it("counts the private downloads per owner, for the notice", () => {
    const accounts = registry(
      account(JON, "jon", false, {
        verifier: { salt: "s", hash: "h", iterations: 1 },
      }),
      account(KID, "kid", true),
      account(3, "ann", false)
    );
    const items = [
      saved(1, JON),
      saved(2, JON),
      saved(3, JON),
      saved(4, KID),
      saved(5, 3),
      saved(6),
    ];
    expect(hiddenGroups(items, KID, accounts)).toEqual([
      { owner: 3, name: "ann", count: 1, unlockable: false },
      { owner: JON, name: "jon", count: 3, unlockable: true },
    ]);
    expect(hiddenGroups(items, JON, accounts)).toEqual([
      { owner: 3, name: "ann", count: 1, unlockable: false },
    ]);
  });

  it("offers the owner's unlock without a word of what the limits hide", () => {
    const verifier = { salt: "s", hash: "h", iterations: 1 };
    const accounts = registry(
      account(JON, "jon", false, { verifier }),
      account(3, "ann", false)
    );
    const items = [
      savedFrom("Northwind", JON),
      savedFrom("Northwind", 3),
      savedFrom("Kiln", JON),
    ];
    const groups = (allowed: string) =>
      hiddenGroups(items, KID, accounts, (i) => i.video.channel === allowed);
    const jon = { owner: JON, name: "jon", unlockable: true };
    expect(groups("Kiln")).toEqual([{ ...jon, count: 1 }]);
    // Ann set up no unlock, so there is nothing to offer her.
    expect(groups("Another")).toEqual([{ ...jon, count: 0 }]);
  });

  it("says when the owner's account was removed from the server", () => {
    const accounts = registry(account(JON, "jon", false, { removed: true }));
    expect(hiddenGroups([saved(1, JON)], KID, accounts)).toEqual([
      { owner: JON, name: "jon", count: 1, unlockable: false, removed: true },
    ]);
    // Removed or not, they stay private.
    expect(isVisible(saved(1, JON), KID, accounts)).toBe(false);
  });

  it("names an owner by the username stored with the video if unknown", () => {
    expect(hiddenGroups([saved(1, 7, "mia")], KID, registry())).toEqual([]);
    // Unknown owners count as sharing, so nothing is hidden; a known one is named.
    const accounts = registry(account(7, "mia-renamed", false));
    expect(hiddenGroups([saved(1, 7, "mia")], KID, accounts)[0].name).toBe(
      "mia-renamed"
    );
  });
});

describe("password verifier", () => {
  it("accepts the password it was made from and nothing else", async () => {
    const v = await createVerifier("correct horse", FAST);
    expect(v.iterations).toBe(FAST);
    expect(await checkVerifier("correct horse", v)).toBe(true);
    expect(await checkVerifier("correct horsf", v)).toBe(false);
    expect(await checkVerifier("", v)).toBe(false);
  });

  it("uses a 16-byte salt and a 32-byte key, and never holds the password", async () => {
    const v = await createVerifier("pw-secret-1", FAST);
    expect(atob(v.salt)).toHaveLength(16);
    expect(atob(v.hash)).toHaveLength(32);
    expect(JSON.stringify(v)).not.toContain("pw-secret-1");
  });

  it("salts each one, so equal passwords differ", async () => {
    const a = await createVerifier("same-password", FAST);
    const b = await createVerifier("same-password", FAST);
    expect(a.salt).not.toBe(b.salt);
    expect(a.hash).not.toBe(b.hash);
  });

  it("is false, not a crash, for a damaged record", async () => {
    const v = await createVerifier("pw", FAST);
    expect(await checkVerifier("pw", { ...v, hash: "%%%" })).toBe(false);
  });
});

function memoryStore(rows: DeviceAccount[] = []) {
  const stored = new Map(rows.map((a) => [a.userId, a]));
  /** Everybody the service worker was told uses the device, in turn. */
  const viewers: (Viewer | null)[] = [];
  const store: AccountStore = {
    getAll: async () => [...stored.values()],
    put: async (a) => void stored.set(a.userId, a),
    putViewer: async (v) => void viewers.push(v),
  };
  return { store, stored, viewers };
}

function user(
  id: number,
  username: string,
  share: boolean,
  extra: Partial<AuthUser> = {}
): AuthUser {
  return {
    id,
    username,
    is_admin: false,
    permissions: ["offline_download"],
    avatar_version: null,
    share_downloads: share,
    two_factor_enabled: false,
    two_factor_enrollment_required: false,
    hide_comments: false,
    hide_youtube_links: false,
    ...extra,
  };
}

const HAS_ITEMS = async () => true;
const NO_ITEMS = async () => false;

describe("DeviceAccounts", () => {
  it("remembers who signed in and whether they share", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST);
    await accounts.record(user(JON, "jon", true));
    expect(accounts.getAccounts().get(JON)).toEqual({
      userId: JON,
      username: "jon",
      shareDownloads: true,
      isAdmin: false,
      permissions: ["offline_download"],
      hideComments: false,
      hideYoutubeLinks: false,
    });
    expect(stored.get(JON)?.verifier).toBeUndefined();
    // A choice made since reaches the copy on the device, with nothing else new.
    await accounts.record(user(JON, "jon", true, { hide_youtube_links: true }));
    expect(stored.get(JON)?.hideYoutubeLinks).toBe(true);
  });

  it("makes a check value at the sign-in of a private account that has downloads here", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    const verifier = stored.get(JON)?.verifier;
    expect(verifier).toBeDefined();
    expect(JSON.stringify(stored.get(JON))).not.toContain("jon-password");
    expect((await accounts.unlock(JON, "jon-password"))?.username).toBe("jon");
    expect(await accounts.unlock(JON, "not-it")).toBeNull();
  });

  it("keeps the check value when the account is seen again without a password", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    const first = stored.get(JON)?.verifier;
    // The server's answer on a later visit (or someone else signing in).
    await accounts.record(user(JON, "jon", false));
    expect(stored.get(JON)?.verifier).toEqual(first);
    expect(await accounts.unlock(JON, "jon-password")).not.toBeNull();
  });

  it("replaces the check value at the next sign-in with a new password", async () => {
    const { store } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "old-password");
    await accounts.record(user(JON, "jon", false), "new-password");
    expect(await accounts.unlock(JON, "old-password")).toBeNull();
    expect(await accounts.unlock(JON, "new-password")).not.toBeNull();
  });

  it("drops the check value when the account shares again", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    await accounts.record(user(JON, "jon", true));
    expect(stored.get(JON)?.shareDownloads).toBe(true);
    expect(stored.get(JON)?.verifier).toBeUndefined();
    expect(await accounts.unlock(JON, "jon-password")).toBeNull();
  });

  it("has nothing to unlock for an account that shares or is unknown", async () => {
    const { store } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(KID, "kid", true), "kid-password");
    expect(await accounts.unlock(KID, "kid-password")).toBeNull();
    expect(await accounts.unlock(99, "x")).toBeNull();
  });

  it("keeps no check value at a sign-in when the account has no downloads here", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, NO_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    expect(stored.get(JON)?.verifier).toBeUndefined();
    expect(await accounts.unlock(JON, "jon-password")).toBeNull();
  });

  it("makes one once the first download is saved and the password is confirmed", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, NO_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    await accounts.setVerifier(JON, "jon-password");
    expect(stored.get(JON)?.verifier).toBeDefined();
    expect((await accounts.unlock(JON, "jon-password"))?.userId).toBe(JON);
  });

  it("refreshes an existing check value at a sign-in even if asked later", async () => {
    const { store } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, NO_ITEMS);
    await accounts.record(user(JON, "jon", false), "x");
    await accounts.setVerifier(JON, "old-password");
    await accounts.record(user(JON, "jon", false), "new-password");
    expect(await accounts.unlock(JON, "old-password")).toBeNull();
    expect(await accounts.unlock(JON, "new-password")).not.toBeNull();
  });

  it("deletes the check value, and keeps the account, with the last download", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    await accounts.clearVerifier(JON);
    expect(stored.get(JON)?.verifier).toBeUndefined();
    expect(stored.get(JON)?.username).toBe("jon");
    await accounts.clearVerifier(JON); // nothing left to delete
    await accounts.clearVerifier(99); // unknown account
  });

  it("does not make a check value for an account that shares", async () => {
    const { store, stored } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(KID, "kid", true), "kid-password");
    await accounts.setVerifier(KID, "kid-password");
    expect(stored.get(KID)?.verifier).toBeUndefined();
  });

  it("loads what an earlier visit stored, offline", async () => {
    const { store } = memoryStore([account(JON, "jon", false)]);
    const accounts = new DeviceAccounts(store, FAST);
    await accounts.load();
    expect(accounts.getAccounts().get(JON)?.username).toBe("jon");
  });

  it("answers whether the signed-in account may see a saved video", async () => {
    const { store } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await accounts.record(user(JON, "jon", false), "jon-password");
    accounts.setViewer({ id: KID, username: "kid", limits: null });
    expect(await accounts.canSee(saved(1, JON))).toBe(false);
    accounts.setViewer({ id: JON, username: "jon", limits: null });
    expect(await accounts.canSee(saved(1, JON))).toBe(true);
  });

  it("follows the limits the server gives, and keeps the last ones", async () => {
    const { store, stored, viewers } = memoryStore();
    const devices = new DeviceAccounts(store, FAST);
    const kiln = [{ url: null, name: "Kiln" }];
    const see = (limits: Viewer["limits"]) => {
      void devices.setViewer({ id: KID, username: "kid", limits });
      return devices.canSee(savedFrom("Northwind", KID));
    };
    await devices.record(user(KID, "kid", true, { allowed_channels: kiln }));
    expect(stored.get(KID)?.allowedChannels).toEqual(kiln);
    expect(await see(kiln)).toBe(false);
    // The service worker knows before the page plays anything.
    expect(viewers[viewers.length - 1]?.limits).toEqual(kiln);

    await devices.record(user(KID, "kid", true, { allowed_channels: null }));
    expect(stored.get(KID)?.allowedChannels).toBeNull();
    expect(await see(null)).toBe(true);
    expect(viewers[viewers.length - 1]?.limits).toBeNull();

    await devices.setViewer(null);
    expect(viewers[viewers.length - 1]).toBeNull();
    expect(await devices.canSee(savedFrom("Kiln", KID))).toBe(false);
  });

  it("notes that nobody is signed in on a page that starts that way", async () => {
    const { store, viewers } = memoryStore();
    await new DeviceAccounts(store, FAST).setViewer(null);
    expect(viewers).toEqual([null]);
  });

  it("notes its viewer again after another tab noted someone else", async () => {
    const { store, viewers } = memoryStore();
    const kid: Viewer = { id: KID, username: "kid", limits: [] };
    const jon: Viewer = { id: JON, username: "jon", limits: null };
    const tab = new DeviceAccounts(store, FAST);
    await tab.setViewer(kid);
    await new DeviceAccounts(store, FAST).setViewer(jon);
    // The server tells this tab again who is signed in.
    await tab.setViewer(kid);
    expect(viewers[viewers.length - 1]).toEqual(kid);
  });

  it("adds the limits to an older version's record", async () => {
    const { store, stored } = memoryStore([account(KID, "kid", true)]);
    const devices = new DeviceAccounts(store, FAST);
    await devices.record(user(KID, "kid", true, { allowed_channels: null }));
    expect(stored.get(KID)?.allowedChannels).toBeNull();
  });

  it("remembers a removed account, until the server knows it again", async () => {
    const { store, stored } = memoryStore();
    const devices = new DeviceAccounts(store, FAST, HAS_ITEMS);
    await devices.record(user(JON, "jon", false), "jon-password");
    await devices.setRemoved(JON, true);
    expect(stored.get(JON)?.removed).toBe(true);
    // Its password opens nothing here any more.
    expect(stored.get(JON)?.verifier).toBeUndefined();
    expect(await devices.unlock(JON, "jon-password")).toBeNull();
    await devices.setRemoved(JON, false);
    expect(stored.get(JON)?.removed).toBeUndefined();
    await devices.setRemoved(JON, true);
    await devices.record(user(JON, "jon", false));
    expect(stored.get(JON)?.removed).toBeUndefined();
    await devices.setRemoved(99, true);
    expect(stored.has(99)).toBe(false);
  });

  it("tells listeners when the registry or the viewer changes", async () => {
    const { store } = memoryStore();
    const accounts = new DeviceAccounts(store, FAST);
    let calls = 0;
    accounts.subscribe(() => (calls += 1));
    accounts.setViewer({ id: JON, username: "jon", limits: null });
    const afterViewer = calls;
    expect(afterViewer).toBeGreaterThan(0);
    accounts.setViewer({ id: JON, username: "jon", limits: null });
    expect(calls).toBe(afterViewer);
    await accounts.record(user(JON, "jon", true));
    expect(calls).toBeGreaterThan(afterViewer);
  });

  it("does not rewrite an unchanged account on every refresh", async () => {
    const { store } = memoryStore();
    let puts = 0;
    const counting: AccountStore = {
      ...store,
      put: async (a) => {
        puts += 1;
        await store.put(a);
      },
    };
    const accounts = new DeviceAccounts(counting, FAST);
    await accounts.record(user(JON, "jon", true));
    await accounts.record(user(JON, "jon", true));
    expect(puts).toBe(1);
  });
});
