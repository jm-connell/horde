/// <reference types="vite/client" />
import { describe, expect, it, vi } from "vitest";
import { moveUnderBase, withBase, withoutBase } from "./basePath";

describe("withBase", () => {
  it("changes nothing at the root", () => {
    for (const url of ["/", "/api/videos", "https://a.example/x", ""])
      expect(withBase(url, "")).toBe(url);
  });

  it("puts the base path before Horde's own paths, once", () => {
    expect(withBase("/", "/horde")).toBe("/horde/");
    expect(withBase("/api/x?u=/api/y", "/horde")).toBe("/horde/api/x?u=/api/y");
    expect(withBase("/horde/api/x", "/horde")).toBe("/horde/api/x");
    expect(withBase("/horde?x=1", "/horde")).toBe("/horde?x=1");
    expect(withBase("/hordes", "/horde")).toBe("/horde/hordes");
    expect(withBase("/api/x", "/apps/horde")).toBe("/apps/horde/api/x");
  });

  it("leaves other addresses alone", () => {
    for (const url of [
      "https://i.ytimg.com/vi/x/hq.jpg",
      "//i.ytimg.com/x",
      "blob:http://a/1",
      "data:image/png;base64,/9j/",
    ])
      expect(withBase(url, "/horde")).toBe(url);
  });
});

it("withoutBase gives the path the app knows", () => {
  expect(withoutBase("/horde/watch/5", "/horde")).toBe("/watch/5");
  expect(withoutBase("/horde/", "/horde")).toBe("/");
  expect(withoutBase("/horde", "/horde")).toBe("/");
  expect(withoutBase("/hordes/x", "/horde")).toBe("/hordes/x");
  expect(withoutBase("/watch/5", "")).toBe("/watch/5");
});

describe("moveUnderBase", () => {
  function browser(url: string, scopes: string[] = [], ofHorde = false) {
    const meta = { delete: vi.fn(() => Promise.resolve(true)) };
    const { origin, pathname, search, hash } = new URL(url);
    const registrations = scopes.map((scope) => ({
      scope,
      unregister: vi.fn(() => Promise.resolve(true)),
    }));
    const win = {
      caches: {
        match: (key: string) =>
          Promise.resolve(
            ofHorde && key === "/__horde-shell-versions" ? {} : undefined
          ),
        open: () => Promise.resolve(meta),
      },
      location: { origin, pathname, search, hash, replace: vi.fn() },
      history: { state: { idx: 1 }, replaceState: vi.fn() },
      navigator: {
        serviceWorker: {
          getRegistrations: () => Promise.resolve(registrations),
        },
      },
    };
    return { win: win as unknown as Window, ...win, registrations };
  }

  it("stays where the app belongs", () => {
    const b = browser("http://h/horde/watch/5");
    expect(moveUnderBase("/horde", b.win)).toBe(false);
    expect(moveUnderBase("", browser("http://h/watch/5").win)).toBe(false);
    expect(b.location.replace).not.toHaveBeenCalled();
    expect(b.history.replaceState).not.toHaveBeenCalled();
  });

  it("adds the slash the service worker and the cookies need", () => {
    const b = browser("http://h/horde?q=x");
    expect(moveUnderBase("/horde", b.win)).toBe(false);
    expect(b.history.replaceState).toHaveBeenCalledWith(
      { idx: 1 },
      "",
      "/horde/?q=x"
    );
  });

  it("ends Horde's old worker at the root, not another app's", async () => {
    const scopes = ["http://h/", "http://h/horde/"];
    const horde = browser("http://h/horde/", scopes, true);
    expect(moveUnderBase("/horde", horde.win)).toBe(false);
    await vi.waitFor(() =>
      expect(horde.registrations[0].unregister).toHaveBeenCalled()
    );
    expect(horde.registrations[1].unregister).not.toHaveBeenCalled();

    const other = browser("http://h/horde/", scopes);
    expect(moveUnderBase("/horde", other.win)).toBe(false);
    await new Promise((done) => setTimeout(done, 20));
    expect(other.registrations[0].unregister).not.toHaveBeenCalled();
  });

  it("moves a page opened at the root, without the root's old worker", async () => {
    const b = browser("http://h:8686/watch/5?t=3#c", [
      "http://h:8686/",
      "http://h:8686/horde/",
    ]);
    expect(moveUnderBase("/horde", b.win)).toBe(true);
    await vi.waitFor(() =>
      expect(b.location.replace).toHaveBeenCalledWith("/horde/watch/5?t=3#c")
    );
    expect(b.registrations[0].unregister).toHaveBeenCalled();
    expect(b.registrations[1].unregister).not.toHaveBeenCalled();
  });

  it("corrects capitals in the base path", async () => {
    const b = browser("http://h/Horde/watch/5?t=3");
    expect(moveUnderBase("/horde", b.win)).toBe(true);
    await vi.waitFor(() =>
      expect(b.location.replace).toHaveBeenCalledWith("/horde/watch/5?t=3")
    );
  });
});

/**
 * Under a base path the browser must never ask for one of Horde's paths as it
 * is written in the code. This finds places that hand one straight to it.
 */
describe("the source", () => {
  // Any path from the root, in any quotes.
  const quoted = "(?:\"/(?!/)[^\"]*\"|'/(?!/)[^']*'|`/(?!/)[^`]*`)";
  const RAW: [what: string, pattern: RegExp][] = [
    ["a request", new RegExp(`\\b(?:fetch|EventSource)\\(\\s*${quoted}`)],
    ["an upload", new RegExp(`\\.open\\(\\s*"[A-Z]+",\\s*${quoted}`)],
    [
      "a plain link or picture",
      new RegExp(`\\b(?:href|src|poster)=(?:${quoted}|\\{\\s*${quoted})`),
    ],
    [
      "a link or picture with a path in it",
      /\b(?:href|src|poster)=\{(?!withBase\()[^}]*["'`]\/(?:api|wiki|docs)\b/,
    ],
    ["a style", /url\(\s*\/(?:api|assets)/],
    [
      "a page load",
      new RegExp(
        `location(?:\\.(?:assign|replace)\\(|(?:\\.href)?\\s*=\\s*)\\s*${quoted}`
      ),
    ],
    ["an entry", new RegExp(`(?:push|replace)State\\([^)]*,\\s*${quoted}\\)`)],
    ["an address", /location\.origin\}\//],
    ["a look at a link", /(?<!withoutBase\([^;]*)getAttribute\("href"\)/],
    [
      "a look at the address",
      /window\.location\.pathname\s*(?:[!=]==|\.startsWith|\+)/,
    ],
  ];
  const files = Object.entries(
    import.meta.glob<string>(
      ["./**/*.{ts,tsx}", "!./**/*.test.*", "!./**/*.d.ts", "!./basePath.ts"],
      { query: "?raw", import: "default", eager: true }
    )
  );

  it("hands no path to the browser without the base path", () => {
    expect(files.length).toBeGreaterThan(300);
    const found = files.flatMap(([file, source]) => {
      // Comments show paths too.
      const text = source
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/^\s*\/\/.*$/gm, "");
      return RAW.flatMap(([what, pattern]) => {
        const hit = pattern.exec(text);
        return hit ? [`${file}: ${what}: ${hit[0].slice(0, 80)}`] : [];
      });
    });
    expect(found).toEqual([]);
  });

  it("would find each of them", () => {
    const samples = [
      'fetch("/api/x")',
      "new EventSource(`/api/x/${id}`)",
      'xhr.open("POST", "/api/x")',
      '<a target="_blank" href="/wiki/">',
      "<img src={`/api/thumbnails/${id}`} />",
      '<a href="/">',
      "<img src={item.url || `/api/backgrounds/${id}`} />",
      "`url(/api/fonts/${id})`",
      'window.location.assign("/setup")',
      'window.history.replaceState(null, "", "/")',
      "`${window.location.origin}/join`",
      'window.location.pathname === "/"',
      'link.getAttribute("href") === "/watch/5"',
    ];
    for (const sample of samples)
      expect(
        RAW.some(([, pattern]) => pattern.test(sample)),
        sample
      ).toBe(true);
  });
});
