/**
 * Who has signed in on this device, and who may see whose offline downloads.
 *
 * Saved videos belong to the account that saved them (`OfflineItem.owner`).
 * An account either shares its downloads with the other accounts on the device
 * or keeps them private. This is privacy between the people who share a
 * device, not encryption: the files stay readable to anyone with full access to
 * the browser profile.
 *
 * An account with parental controls sees only the saved videos of its channels,
 * whoever saved them, its own included (`offline/limits`).
 *
 * Because the connection may be gone, the sharing choice and the limits of every
 * account that signed in here are kept on the device (refreshed whenever the
 * server answers).
 * For an account that does not share, the registry can also keep a check value
 * for its password, so the owner can unlock the downloads with no connection and
 * nobody is locked out of them (see `createVerifier`). A check value is a
 * crackable derivative of the password, so it exists on a device only while the
 * device holds downloads owned by that account: it is made when that account
 * saves its first download there (the password confirmed with the server), or at
 * a sign-in when the downloads are already there, and deleted with the last one.
 */
import type { AuthUser } from "../types";
import {
  getAllDeviceAccounts,
  getAllItems,
  putDeviceAccount,
  writeViewer,
  type DeviceAccount,
  type OfflineItem,
  type PasswordVerifier,
  type Viewer,
} from "./db";
import { allowsVideo, limitsOf } from "./limits";

/** PBKDF2-SHA256 work factor (the OWASP recommendation for this function). */
export const VERIFIER_ITERATIONS = 600_000;
const SALT_BYTES = 16;
const KEY_BYTES = 32;

function toBase64(bytes: Uint8Array): string {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}

function fromBase64(text: string): Uint8Array<ArrayBuffer> {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

async function derive(
  password: string,
  salt: Uint8Array<ArrayBuffer>,
  iterations: number
): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveBits"]
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt, iterations },
    key,
    KEY_BYTES * 8
  );
  return new Uint8Array(bits);
}

/**
 * A check value for `password`: PBKDF2-SHA256 with a random 16-byte salt and a
 * 32-byte output. The password itself is never stored and the value never
 * leaves the device.
 */
export async function createVerifier(
  password: string,
  iterations: number = VERIFIER_ITERATIONS
): Promise<PasswordVerifier> {
  const salt = crypto.getRandomValues(new Uint8Array(SALT_BYTES));
  const hash = await derive(password, salt, iterations);
  return { salt: toBase64(salt), hash: toBase64(hash), iterations };
}

/** Whether `password` is the one `verifier` was made from. */
export async function checkVerifier(
  password: string,
  verifier: PasswordVerifier
): Promise<boolean> {
  try {
    const expected = fromBase64(verifier.hash);
    const actual = await derive(
      password,
      fromBase64(verifier.salt),
      verifier.iterations
    );
    if (actual.length !== expected.length) return false;
    // Compare every byte, so the time does not say where they differ.
    let diff = 0;
    for (let i = 0; i < actual.length; i++) diff |= actual[i] ^ expected[i];
    return diff === 0;
  } catch (err) {
    console.warn("Could not check the password against this device", err);
    return false;
  }
}

export type AccountRegistry = ReadonlyMap<number, DeviceAccount>;

/**
 * Whether `viewer` (the signed-in account, null when nobody is) may see a
 * saved video: their own, one saved before owners were recorded, or one whose
 * owner shares downloads (or is not known on this device).
 */
export function isVisible(
  item: Pick<OfflineItem, "owner">,
  viewer: number | null,
  registry: AccountRegistry
): boolean {
  if (item.owner === undefined || item.owner === viewer) return true;
  const owner = registry.get(item.owner);
  return owner === undefined || owner.shareDownloads;
}

/**
 * Whether `viewer` may watch a saved video at all: `isVisible`, within the
 * viewer's own limits. With nobody signed in (null) no copy is handed out.
 *
 * `undefined`: the service worker does not know who uses the device (the app was
 * just updated, or there was no room to note it). It then answers as it always
 * did, unless an account here has limits, or may have: then the page has to say
 * (`pageAllows` in sw.ts).
 */
export function mayWatch(
  item: Pick<OfflineItem, "owner" | "video">,
  viewer: Viewer | null | undefined,
  registry: AccountRegistry
): boolean {
  if (viewer === undefined)
    return [...registry.values()].every((a) => limitsOf(a) === null);
  return (
    viewer !== null &&
    allowsVideo(viewer.limits, item.video) &&
    isVisible(item, viewer.id, registry)
  );
}

/** The account the server says is signed in, as this device keeps it. */
export function viewerOf(user: AuthUser | null | undefined): Viewer | null {
  if (!user) return null;
  return {
    id: user.id,
    username: user.username,
    limits: limitsOf({
      isAdmin: user.is_admin,
      permissions: user.permissions,
      allowedChannels: user.allowed_channels,
    }),
  };
}

/** Private downloads of one other account, for the notice that mentions them. */
export interface HiddenGroup {
  owner: number;
  name: string;
  /** 0: the viewer's limits allow none of them, so there is no word of them;
   *  only their owner can still unlock them. */
  count: number;
  /** The device can check this account's password (unlock with no connection). */
  unlockable: boolean;
  /** The account is gone, so whoever uses the device may delete them. */
  removed?: boolean;
}

/** The items `viewer` may not see, counted per owner within the viewer's limits. */
export function hiddenGroups(
  items: readonly OfflineItem[],
  viewer: number | null,
  registry: AccountRegistry,
  allows: (item: OfflineItem) => boolean = () => true
): HiddenGroup[] {
  const groups = new Map<number, HiddenGroup>();
  for (const item of items) {
    if (item.owner === undefined || isVisible(item, viewer, registry)) continue;
    const counted = allows(item) ? 1 : 0;
    const group = groups.get(item.owner);
    if (group) {
      group.count += counted;
      continue;
    }
    const account = registry.get(item.owner);
    groups.set(item.owner, {
      owner: item.owner,
      name: account?.username ?? item.ownerName ?? "another account",
      count: counted,
      unlockable: account?.verifier !== undefined,
      ...(account?.removed ? { removed: true } : {}),
    });
  }
  return [...groups.values()]
    .filter((g) => g.count > 0 || g.unlockable)
    .sort((a, b) => a.name.localeCompare(b.name));
}

function sameAccount(a: DeviceAccount, b: DeviceAccount): boolean {
  return (
    a.username === b.username &&
    a.shareDownloads === b.shareDownloads &&
    a.isAdmin === b.isAdmin &&
    a.removed === b.removed &&
    a.verifier === b.verifier &&
    // A record of an older version has none, which is not the same as null.
    JSON.stringify(a.allowedChannels) === JSON.stringify(b.allowedChannels) &&
    a.hideComments === b.hideComments &&
    a.hideYoutubeLinks === b.hideYoutubeLinks &&
    a.permissions.length === b.permissions.length &&
    a.permissions.every((p, i) => p === b.permissions[i])
  );
}

/** The registry as stored; swapped for a memory one in tests. */
export interface AccountStore {
  getAll(): Promise<DeviceAccount[]>;
  put(account: DeviceAccount): Promise<void>;
  /** Tell the service worker who uses the device now. */
  putViewer(viewer: Viewer | null): Promise<void>;
}

const indexedDbStore: AccountStore = {
  getAll: getAllDeviceAccounts,
  put: putDeviceAccount,
  putViewer: writeViewer,
};

/** Whether this device holds downloads saved by the account (swapped in tests). */
export type OwnsItems = (userId: number) => Promise<boolean>;

const ownsItemsInIndexedDb: OwnsItems = async (userId) => {
  try {
    return (await getAllItems()).some((item) => item.owner === userId);
  } catch (err) {
    console.warn("Could not look for this account's downloads", err);
    return false;
  }
};

const NO_ACCOUNTS: AccountRegistry = new Map();

export class DeviceAccounts {
  private accounts: AccountRegistry = NO_ACCOUNTS;
  private viewer: Viewer | null = null;
  /** The last note of the viewer for the service worker. */
  private noting: Promise<void> = Promise.resolve();
  private loading: Promise<void> | null = null;
  private listeners = new Set<() => void>();
  private setupFor: number | null = null;

  constructor(
    private store: AccountStore = indexedDbStore,
    private iterations: number = VERIFIER_ITERATIONS,
    private ownsItems: OwnsItems = ownsItemsInIndexedDb
  ) {}

  /** Read the stored registry (once). Never rejects: the device may lack storage. */
  load(): Promise<void> {
    this.loading ??= (async () => {
      try {
        const rows = await this.store.getAll();
        // Whatever was recorded while this loaded is newer than what is stored.
        this.accounts = new Map([
          ...rows.map((a): [number, DeviceAccount] => [a.userId, a]),
          ...this.accounts,
        ]);
        this.notify();
      } catch (err) {
        console.warn("Could not read the accounts known to this device", err);
      }
    })();
    return this.loading;
  }

  getAccounts = (): AccountRegistry => this.accounts;

  getViewer = (): Viewer | null => this.viewer;

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  /**
   * Called whenever the signed-in account, or what it may watch, is
   * (re)established or cleared. Resolves once the service worker can know.
   */
  setViewer(viewer: Viewer | null): Promise<void> {
    const changed = JSON.stringify(viewer) !== JSON.stringify(this.viewer);
    this.viewer = viewer;
    // One after the other, so the last one stands.
    this.noting = this.noting
      .then(() => this.store.putViewer(viewer))
      .catch((err) => {
        console.warn("Could not note who uses this device", err);
      });
    if (changed) this.notify();
    return this.noting;
  }

  /** The account the UI should ask to confirm a password for (see `requestSetup`). */
  getSetupRequest = (): number | null => this.setupFor;

  /**
   * Ask the UI to get this account's password so the device can keep a check
   * value for it: the account has just saved its first download here.
   */
  requestSetup(userId: number): void {
    this.setupFor = userId;
    this.notify();
  }

  dismissSetup(): void {
    if (this.setupFor === null) return;
    this.setupFor = null;
    this.notify();
  }

  /** Whether the device can check this account's password with no connection. */
  hasVerifier(userId: number): boolean {
    return this.accounts.get(userId)?.verifier !== undefined;
  }

  /**
   * Note an account the server says is signed in. `password` is given only at
   * a sign-in (the one moment it is at hand). An account that does not share
   * gets a check value made from it only if the device already holds its
   * downloads, or already had a check value (which is replaced). Without a
   * password, the old check value stays (it is kept across sign-outs). An
   * account that shares needs none, so its check value is deleted.
   */
  async record(user: AuthUser, password?: string): Promise<void> {
    await this.load();
    const existing = this.accounts.get(user.id);
    const shareDownloads = user.share_downloads;
    let verifier: PasswordVerifier | undefined;
    if (!shareDownloads) {
      verifier = existing?.verifier;
      if (
        password !== undefined &&
        (verifier !== undefined || (await this.ownsItems(user.id)))
      ) {
        verifier = await this.tryCreateVerifier(password, verifier);
      }
    }
    const next: DeviceAccount = {
      userId: user.id,
      username: user.username,
      shareDownloads,
      isAdmin: user.is_admin,
      permissions: user.permissions,
      allowedChannels: user.allowed_channels,
      hideComments: user.hide_comments,
      hideYoutubeLinks: user.hide_youtube_links,
      ...(verifier ? { verifier } : {}),
    };
    if (password === undefined && existing && sameAccount(existing, next))
      return;
    await this.put(next);
  }

  /**
   * Keep a check value for an account that does not share (its password was
   * just confirmed with the server). Does nothing for an unknown account.
   */
  async setVerifier(userId: number, password: string): Promise<void> {
    await this.load();
    const account = this.accounts.get(userId);
    if (!account || account.shareDownloads) return;
    const verifier = await this.tryCreateVerifier(password, account.verifier);
    if (verifier) await this.put({ ...account, verifier });
  }

  /** Forget the check value: the account has no downloads left on this device. */
  async clearVerifier(userId: number): Promise<void> {
    await this.load();
    const account = this.accounts.get(userId);
    if (!account?.verifier) return;
    const without: DeviceAccount = { ...account };
    delete without.verifier;
    await this.put(without);
  }

  /** Note whether the server still has this account. */
  async setRemoved(userId: number, removed: boolean): Promise<void> {
    await this.load();
    const account = this.accounts.get(userId);
    if (!account || Boolean(account.removed) === removed) return;
    const next: DeviceAccount = { ...account };
    if (removed) {
      next.removed = true;
      // Nobody may act as it any more, here either.
      delete next.verifier;
    } else {
      delete next.removed;
    }
    await this.put(next);
  }

  private async tryCreateVerifier(
    password: string,
    fallback: PasswordVerifier | undefined
  ): Promise<PasswordVerifier | undefined> {
    try {
      return await createVerifier(password, this.iterations);
    } catch (err) {
      // No WebCrypto outside a secure context (plain http), where nothing can
      // be saved for offline anyway.
      console.warn("Could not make an offline unlock for this account", err);
      return fallback;
    }
  }

  private async put(next: DeviceAccount): Promise<void> {
    this.accounts = new Map(this.accounts).set(next.userId, next);
    this.notify();
    try {
      await this.store.put(next);
    } catch (err) {
      console.warn("Could not remember this account on this device", err);
    }
  }

  /** Whether the signed-in account's limits allow this saved video. */
  allows(item: Pick<OfflineItem, "video">): boolean {
    return this.viewer !== null && allowsVideo(this.viewer.limits, item.video);
  }

  /** Whether the signed-in account may see this saved video. */
  async canSee(item: Pick<OfflineItem, "owner" | "video">): Promise<boolean> {
    await this.load();
    // The service worker is asked for the video next: it must know by then.
    await this.noting;
    return mayWatch(item, this.viewer, this.accounts);
  }

  /** The account, if `password` is right and the device holds its check value. */
  async unlock(
    userId: number,
    password: string
  ): Promise<DeviceAccount | null> {
    await this.load();
    const account = this.accounts.get(userId);
    if (!account?.verifier) return null;
    return (await checkVerifier(password, account.verifier)) ? account : null;
  }

  private notify(): void {
    for (const fn of this.listeners) fn();
  }
}

/** The app's instance; AuthContext keeps the viewer and the registry current. */
export const deviceAccounts = new DeviceAccounts();
