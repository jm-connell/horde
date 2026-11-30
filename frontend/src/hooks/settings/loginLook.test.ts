import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEFAULTS, STORAGE_KEY } from "./defaults";
import { clearLocalSettings, loadSettings, persistLocal } from "./localStore";
import {
  LOGIN_LOOK_FIELDS,
  LOGIN_LOOK_IMAGE_MAX_BYTES,
  LOGIN_LOOK_KEY,
  loadLoginLook,
  loadLoginLookImage,
  lookOf,
  saveLoginLook,
  syncLoginLookImage,
  type LoginLook,
  type LoginLookImage,
  type LoginLookImageStore,
} from "./loginLook";
import type { Settings } from "./types";

/** localStorage that records every key it is asked for. */
function recordingStorage() {
  const map = new Map<string, string>();
  const touched: string[] = [];
  return {
    map,
    touched,
    getItem: (k: string) => (touched.push(k), map.get(k) ?? null),
    setItem: (k: string, v: string) => void (touched.push(k), map.set(k, v)),
    removeItem: (k: string) => void (touched.push(k), map.delete(k)),
  };
}

let storage: ReturnType<typeof recordingStorage>;

beforeEach(() => {
  storage = recordingStorage();
  vi.stubGlobal("window", {
    localStorage: storage,
    sessionStorage: recordingStorage(),
    dispatchEvent: () => true,
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const userSettings: Settings = {
  ...DEFAULTS,
  theme: "oled",
  backgroundEffect: "rain",
  backgroundOpacity: 0.8,
  backgroundEffectOptions: { rain: { angle: 20 } },
  translucentPanelStrength: 0.2,
  customCss: "body { color: red }",
  customCssEnabled: true,
  uiFont: "my-font",
  customFonts: [{ id: "my-font", name: "Mine", source: "file" }],
  searchHistory: ["something private"],
  volume: 0.3,
};

function lookWith(patch: Partial<LoginLook>): LoginLook {
  return { ...lookOf(DEFAULTS), ...patch };
}

describe("the login look snapshot", () => {
  it("keeps the appearance fields and nothing else", () => {
    const look = lookOf(userSettings);
    expect(Object.keys(look).sort()).toEqual([...LOGIN_LOOK_FIELDS].sort());
    expect(look).toMatchObject({
      theme: "oled",
      backgroundEffect: "rain",
      backgroundOpacity: 0.8,
      backgroundEffectOptions: { rain: { angle: 20 } },
      translucentPanelStrength: 0.2,
    });
    const keys: string[] = Object.keys(look);
    for (const privateKey of [
      "customCss",
      "customCssEnabled",
      "uiFont",
      "customFonts",
      "searchHistory",
      "volume",
    ]) {
      expect(keys).not.toContain(privateKey);
    }
  });

  it("is saved and read back under its own key only", () => {
    saveLoginLook(lookOf(userSettings));
    expect(loadLoginLook()).toEqual(lookOf(userSettings));
    expect(new Set(storage.touched)).toEqual(new Set([LOGIN_LOOK_KEY]));
    expect(storage.map.has(STORAGE_KEY)).toBe(false);
  });

  it("is none when nothing was saved or what was saved is not a look", () => {
    expect(loadLoginLook()).toBeNull();
    storage.map.set(LOGIN_LOOK_KEY, "{not json");
    expect(loadLoginLook()).toBeNull();
    storage.map.set(LOGIN_LOOK_KEY, "[1,2]");
    expect(loadLoginLook()).toBeNull();
  });

  it("checks what it reads like settings, and drops anything else", () => {
    storage.map.set(
      LOGIN_LOOK_KEY,
      JSON.stringify({
        theme: "not-a-theme",
        backgroundOpacity: 7,
        customCss: "body { display: none }",
        searchHistory: ["x"],
      })
    );
    const look = loadLoginLook();
    expect(look?.theme).toBe("default");
    expect(look?.backgroundOpacity).toBe(1);
    expect(Object.keys(look ?? {})).not.toContain("customCss");
    expect(Object.keys(look ?? {})).not.toContain("searchHistory");
  });

  it("never reaches the settings cache, and survives clearing it", () => {
    persistLocal({ ...DEFAULTS, theme: "nord" });
    saveLoginLook(lookOf(userSettings));
    expect(loadSettings().theme).toBe("nord");

    // Signing in or out clears the cache; the look stays for the sign-in page.
    clearLocalSettings();
    expect(storage.map.has(STORAGE_KEY)).toBe(false);
    expect(loadSettings()).toEqual(DEFAULTS);
    expect(loadLoginLook()?.theme).toBe("oled");

    // Reading the look while signed out writes nothing anywhere.
    storage.touched.length = 0;
    loadLoginLook();
    expect(storage.touched).toEqual([LOGIN_LOOK_KEY]);
    expect(storage.map.has(STORAGE_KEY)).toBe(false);
  });
});

function memoryImageStore(initial: LoginLookImage | null = null) {
  let current = initial;
  const store: LoginLookImageStore & { current: () => LoginLookImage | null } =
    {
      get: async () => current,
      put: async (image) => {
        current = image;
      },
      clear: async () => {
        current = null;
      },
      current: () => current,
    };
  return store;
}

function imageResponse(
  blob: Blob,
  { ok = true, length }: { ok?: boolean; length?: number } = {}
) {
  const cancel = vi.fn(async () => undefined);
  const headers = new Headers();
  if (length !== undefined) headers.set("content-length", String(length));
  const res = {
    ok,
    headers,
    body: { cancel },
    blob: async () => blob,
  } as unknown as Response;
  return { res, cancel };
}

describe("the copy of the background image", () => {
  const picture = new Blob(["png bytes"], { type: "image/png" });
  const withImage = (id: string) =>
    lookWith({
      backgroundEffect: "custom-image",
      customBackgroundId: id,
      customBackgroundMime: "image/png",
    });

  it("is fetched with the session and kept when the look shows one", async () => {
    const look = withImage("bg1");
    saveLoginLook(look);
    const store = memoryImageStore();
    const fetchImage = vi.fn(async () => imageResponse(picture).res);
    await syncLoginLookImage(look, store, fetchImage);
    expect(fetchImage).toHaveBeenCalledWith("/api/backgrounds/bg1", {
      credentials: "same-origin",
    });
    expect(store.current()).toEqual({ id: "bg1", blob: picture });
    expect(await loadLoginLookImage("bg1", store)).toBe(picture);
    // Another image is not this one.
    expect(await loadLoginLookImage("bg2", store)).toBeNull();
  });

  it("is not fetched again while the image stays the same", async () => {
    const look = withImage("bg1");
    saveLoginLook(look);
    const store = memoryImageStore({ id: "bg1", blob: picture });
    const fetchImage = vi.fn(async () => imageResponse(picture).res);
    await syncLoginLookImage(look, store, fetchImage);
    expect(fetchImage).not.toHaveBeenCalled();
    expect(store.current()?.id).toBe("bg1");
  });

  it("is dropped when the look no longer shows an image", async () => {
    const look = lookWith({
      backgroundEffect: "rain",
      customBackgroundId: "bg1",
    });
    saveLoginLook(look);
    const store = memoryImageStore({ id: "bg1", blob: picture });
    const fetchImage = vi.fn(async () => imageResponse(picture).res);
    await syncLoginLookImage(look, store, fetchImage);
    expect(fetchImage).not.toHaveBeenCalled();
    expect(store.current()).toBeNull();
  });

  it("is left out when it is too big, failing or replaced meanwhile", async () => {
    const look = withImage("bg2");
    saveLoginLook(look);

    // Too big by its header: the download is stopped, the old copy dropped.
    const store = memoryImageStore({ id: "bg1", blob: picture });
    const big = imageResponse(picture, {
      length: LOGIN_LOOK_IMAGE_MAX_BYTES + 1,
    });
    await syncLoginLookImage(look, store, async () => big.res);
    expect(big.cancel).toHaveBeenCalled();
    expect(store.current()).toBeNull();

    // Too big with no header.
    const huge = new Blob([new Uint8Array(LOGIN_LOOK_IMAGE_MAX_BYTES + 1)]);
    await syncLoginLookImage(look, store, async () => imageResponse(huge).res);
    expect(store.current()).toBeNull();

    // The server refused it.
    const refused = imageResponse(picture, { ok: false }).res;
    await syncLoginLookImage(look, store, async () => refused);
    expect(store.current()).toBeNull();

    // The look moved on to another image while this one downloaded.
    await syncLoginLookImage(look, store, async () => {
      saveLoginLook(withImage("bg3"));
      return imageResponse(picture).res;
    });
    expect(store.current()).toBeNull();
  });
});
