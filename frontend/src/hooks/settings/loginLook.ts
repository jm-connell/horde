import { getJson, setJson } from "../../storage";
import { normalizeSettings } from "./migrations";
import type { Settings } from "./types";
import { withBase } from "../../basePath";

/**
 * The look of the last account signed in on this browser, worn by its sign-in
 * page: theme, sizes, background and panels, nothing else.
 *
 * It has its own key and never passes through `horde.settings`: that cache is
 * wiped on sign-in and sign-out, and preferences found in it with no owner may
 * be uploaded to an administrator's account (`adoptSettingsOwner`). Signing out
 * keeps this one, so the sign-in page still has it.
 */
export const LOGIN_LOOK_KEY = "horde.login-look";

export const LOGIN_LOOK_FIELDS = [
  "theme",
  "customColors",
  "fontSize",
  "textSize",
  "backgroundEffect",
  "backgroundOpacity",
  "backgroundEffectSpeed",
  "backgroundEffectSize",
  "backgroundEffectColorMode",
  "backgroundEffectColor",
  "backgroundEffectOptions",
  "flowingGradientPreset",
  "customBackgroundId",
  "customBackgroundMime",
  "customBackgroundBlur",
  "customBackgroundTint",
  "customBackgroundTintOpacity",
  "pauseBackgroundWhileWatching",
  "translucentPanelStrength",
  "translucentPanelBlur",
  "translucentPanelTintEnabled",
  "translucentPanelTint",
  "translucentPanelTintStrength",
  "translucentPanelLegibility",
] as const satisfies readonly (keyof Settings)[];

export type LoginLook = Pick<Settings, (typeof LOGIN_LOOK_FIELDS)[number]>;

/** The appearance fields of `settings`, and only those. */
export function lookOf(settings: Settings): LoginLook {
  return Object.fromEntries(
    LOGIN_LOOK_FIELDS.map((key) => [key, settings[key]])
  ) as LoginLook;
}

function isPlainObject(value: unknown): value is Partial<Settings> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The saved look, checked field by field like settings are; null if none. */
export function loadLoginLook(): LoginLook | null {
  const stored = getJson<Partial<Settings> | null>(
    LOGIN_LOOK_KEY,
    isPlainObject,
    null
  );
  if (!stored) return null;
  try {
    return lookOf(normalizeSettings(stored));
  } catch {
    return null;
  }
}

export function saveLoginLook(look: LoginLook): void {
  setJson(LOGIN_LOOK_KEY, look);
}

/** The background image the look shows, if it is an uploaded one. */
/** The id of the uploaded background `look` shows, if it shows one. */
export function imageIdOf(look: LoginLook | null): string | null {
  return look?.backgroundEffect === "custom-image"
    ? look.customBackgroundId
    : null;
}

/**
 * The largest background copied for the sign-in page. Uploading warns above
 * the same size; a bigger one leaves the page without its image.
 */
export const LOGIN_LOOK_IMAGE_MAX_BYTES = 10 * 1024 * 1024;

export interface LoginLookImage {
  id: string;
  blob: Blob;
}

/** Where the copy of the background image is kept (IndexedDB; a double in tests). */
export interface LoginLookImageStore {
  get(): Promise<LoginLookImage | null>;
  put(image: LoginLookImage): Promise<void>;
  clear(): Promise<void>;
}

// The signed-out page cannot fetch /api/backgrounds (it needs a session), and
// Cache Storage is missing over plain http, so the image is kept as a Blob.
const IMAGE_DB = "horde-login-look";
const IMAGE_STORE = "image";
const IMAGE_KEY = "current";

function openImageDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IMAGE_DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(IMAGE_STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function inImageStore<T>(
  mode: IDBTransactionMode,
  run: (store: IDBObjectStore) => IDBRequest<T>
): Promise<T> {
  const db = await openImageDb();
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction(IMAGE_STORE, mode);
      const req = run(tx.objectStore(IMAGE_STORE));
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

function isImage(value: unknown): value is LoginLookImage {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { id?: unknown }).id === "string" &&
    (value as { blob?: unknown }).blob instanceof Blob
  );
}

export const idbImageStore: LoginLookImageStore = {
  async get() {
    const value: unknown = await inImageStore("readonly", (s) =>
      s.get(IMAGE_KEY)
    );
    return isImage(value) ? value : null;
  },
  async put(image) {
    await inImageStore("readwrite", (s) => s.put(image, IMAGE_KEY));
  },
  async clear() {
    await inImageStore("readwrite", (s) => s.delete(IMAGE_KEY));
  },
};

/**
 * Keep the copy of the background image in step with `look` (signed in, so the
 * server hands it over): fetch it when the image changes, drop it when the
 * look no longer shows one. A copy that is too big or cannot be fetched is left
 * out, and the sign-in page shows the look without its image.
 */
export async function syncLoginLookImage(
  look: LoginLook,
  store: LoginLookImageStore = idbImageStore,
  fetchImage: (url: string, init: RequestInit) => Promise<Response> = (
    url,
    init
  ) => fetch(withBase(url), init)
): Promise<void> {
  const id = imageIdOf(look);
  const stored = await store.get();
  if (stored?.id === id) return;
  if (stored) await store.clear();
  if (!id) return;
  const res = await fetchImage(`/api/backgrounds/${encodeURIComponent(id)}`, {
    credentials: "same-origin",
  });
  if (!res.ok) return;
  if (Number(res.headers.get("content-length")) > LOGIN_LOOK_IMAGE_MAX_BYTES) {
    void res.body?.cancel();
    return;
  }
  const blob = await res.blob();
  if (blob.size > LOGIN_LOOK_IMAGE_MAX_BYTES) return;
  // The look moved on while this downloaded: its own sync keeps that image.
  if (imageIdOf(loadLoginLook()) !== id) return;
  await store.put({ id, blob });
}

/** Drop the stored copy for good (a factory reset of this browser). */
export function deleteLoginLookImage(): void {
  try {
    indexedDB.deleteDatabase(IMAGE_DB);
  } catch {
    // No IndexedDB in this browser, so no copy to delete.
  }
}

/** The stored copy of image `id`, or null when there is none. */
export async function loadLoginLookImage(
  id: string,
  store: LoginLookImageStore = idbImageStore
): Promise<Blob | null> {
  const stored = await store.get();
  return stored?.id === id ? stored.blob : null;
}
