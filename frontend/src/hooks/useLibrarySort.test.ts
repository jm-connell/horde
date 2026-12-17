import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadSavedLibrarySort, saveLibrarySort } from "./useLibrarySort";

const KEY = "horde.library-sort";
const HOUR = 60 * 60 * 1000;
const NOW = Date.parse("2026-10-23T12:00:00Z");

let saved: Map<string, string>;

beforeEach(() => {
  saved = new Map();
  const storage = {
    getItem: (k: string) => saved.get(k) ?? null,
    setItem: (k: string, v: string) => void saved.set(k, v),
    removeItem: (k: string) => void saved.delete(k),
  };
  vi.stubGlobal("window", { localStorage: storage, sessionStorage: storage });
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the library sort picked on this browser", () => {
  it("is none until one is picked", () => {
    expect(loadSavedLibrarySort()).toBeNull();
  });

  it("comes back with its direction and shuffle for three hours", () => {
    saveLibrarySort({ sort: "random", order: "asc", randomSeed: 7 });
    vi.setSystemTime(NOW + 3 * HOUR);
    expect(loadSavedLibrarySort()).toEqual({
      sort: "random",
      order: "asc",
      randomSeed: 7,
    });
  });

  it("is forgotten after three hours, so the account's default applies again", () => {
    saveLibrarySort({ sort: "title", order: "asc" });
    vi.setSystemTime(NOW + 3 * HOUR + 1);
    expect(loadSavedLibrarySort()).toBeNull();
    expect(saved.has(KEY)).toBe(false);
  });

  it("ignores a stored value that is not a sort the library offers", () => {
    for (const stored of [
      "{not json",
      JSON.stringify({ sort: "bitrate", order: "asc", savedAt: NOW }),
      JSON.stringify({ sort: "title", order: "sideways", savedAt: NOW }),
      JSON.stringify({ sort: "title", order: "asc" }),
      JSON.stringify("title"),
    ]) {
      saved.set(KEY, stored);
      expect(loadSavedLibrarySort(), stored).toBeNull();
    }
  });
});
