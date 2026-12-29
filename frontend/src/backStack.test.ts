import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UNSAFE_createBrowserHistory as createBrowserHistory } from "react-router";
import { BackStack } from "./backStack";

/** A browser tab: its history moves a moment after it is asked to. */
class Tab {
  entries: { state: Record<string, unknown> | null; url: string }[] = [
    { state: null, url: "http://horde/playlists" },
  ];
  at = 0;
  /** Set to make `history.go` do nothing. */
  stuck = false;
  listeners: ((e: PopStateEvent) => void)[] = [];
  /** What input is heard by, and whether the browser counts it as such. */
  inputs: (() => void)[] = [];
  navigator = { userActivation: { isActive: true } };
  scrollX = 0;
  scrollY = 0;
  document = {};

  get location() {
    return new URL(this.entries[this.at].url);
  }
  get history() {
    const current = () => this.entries[this.at];
    return {
      get state() {
        return current().state;
      },
      pushState: (state: never, _: string, url?: string) => {
        const to = new URL(url ?? this.location, this.location).href;
        this.entries.splice(this.at + 1, Infinity, { state, url: to });
        this.at += 1;
      },
      replaceState: (state: never, _: string, url?: string) => {
        const to = new URL(url ?? this.location, this.location).href;
        this.entries[this.at] = { state, url: to };
      },
      go: (delta: number) =>
        void setTimeout(() => {
          if (this.stuck || !this.entries[this.at + delta]) return;
          this.at += delta;
          const { state } = this.entries[this.at];
          this.listeners.forEach((l) => l({ state } as PopStateEvent));
        }, 10),
    };
  }
  addEventListener(type: string, listener: (e: PopStateEvent) => void) {
    if (type === "popstate") this.listeners.push(listener);
    if (type === "mousedown") this.inputs.push(listener as () => void);
  }
  /** The person touches the page. */
  touch() {
    this.inputs.forEach((l) => l());
  }
  requestAnimationFrame(callback: () => void) {
    setTimeout(callback, 0);
  }
  scrollTo(x: number, y: number) {
    this.scrollX = x;
    this.scrollY = y;
  }

  /** The app starting in this tab (again, after a reload). */
  load() {
    this.listeners = [];
    this.inputs = [];
    const stack = new BackStack(this as unknown as Window);
    const router = createBrowserHistory({
      window: stack.window,
      v5Compat: true,
    });
    const visited: string[] = [];
    router.listen(({ location }) =>
      visited.push(location.pathname + location.search)
    );
    return { stack, router, visited };
  }
  get paths() {
    return this.entries.map((e) => e.url.replace("http://horde", ""));
  }
  async press(delta: -1 | 1) {
    this.history.go(delta);
    await settle();
  }
}

/** Every timer, ours and the tab's, has run (a stuck move's too). */
const settle = () => vi.advanceTimersByTimeAsync(100);

let tab: Tab;
beforeEach(() => {
  vi.useFakeTimers();
  tab = new Tab();
});
afterEach(() => vi.useRealTimers());

/** A dialog, registered as useBackToClose does. */
function appear(stack: BackStack) {
  const state = { open: true, busy: false, remove: () => {} };
  const remove = stack.add(() => {
    if (state.busy) return false;
    state.open = false;
  });
  state.remove = () => {
    state.open = false;
    remove();
  };
  return state;
}

/** Playlists, then the library. */
async function open() {
  const app = tab.load();
  app.router.push("/");
  await settle();
  app.visited.length = 0;
  /** One that the person opens. */
  const dialog = () => {
    tab.touch();
    return appear(app.stack);
  };
  return { ...app, dialog };
}

describe("BackStack", () => {
  it("closes what is open from the top, then leaves the page", async () => {
    const { dialog, visited, stack } = await open();
    const sheet = dialog();
    await settle();
    const question = dialog();
    await settle();

    await tab.press(-1);
    expect([sheet.open, question.open]).toEqual([true, false]);
    await tab.press(-1);
    expect(sheet.open).toBe(false);
    expect(stack.open).toBe(false);
    // The router saw none of it.
    expect(visited).toEqual([]);
    await tab.press(-1);
    expect(visited).toEqual(["/playlists"]);
  });

  it("leaves no entry behind for one closed another way", async () => {
    const { dialog, visited } = await open();
    for (let i = 0; i < 3; i += 1) {
      const d = dialog();
      await settle();
      d.remove();
      await settle();
    }
    expect(visited).toEqual([]);
    await tab.press(-1);
    expect(visited).toEqual(["/playlists"]);
    // Forward is the library, and no further: the dialogs' entry is spent.
    await tab.press(1);
    expect(visited).toEqual(["/playlists", "/"]);
    await tab.press(1);
    expect(tab.at).toBe(1);
    expect(visited).toEqual(["/playlists", "/"]);
  });

  it("hands the entry of a dialog over to the one it opens", async () => {
    const { dialog } = await open();
    const first = dialog();
    await settle();
    first.remove();
    const second = dialog();
    await settle();
    expect(tab.paths).toEqual(["/playlists", "/", "/"]);
    await tab.press(-1);
    expect(second.open).toBe(false);
    expect(tab.at).toBe(1);
  });

  it("puts a page opened from a dialog in the dialog's place", async () => {
    const { dialog, router, visited } = await open();
    const d = dialog();
    await settle();
    router.push("/settings");
    d.remove();
    await settle();
    expect(tab.paths).toEqual(["/playlists", "/", "/settings"]);
    await tab.press(-1);
    await tab.press(1);
    expect(visited).toEqual(["/settings", "/", "/settings"]);
  });

  it("holds a navigation made while it goes back over an entry", async () => {
    const { dialog, router, visited } = await open();
    const d = dialog();
    await settle();
    d.remove();
    await vi.advanceTimersByTimeAsync(5);
    router.push("/watch/1");
    router.replace("/watch/1?t=5");
    // The router is there already, the address bar in a moment.
    expect(router.location.pathname).toBe("/watch/1");
    expect(router.location.search).toBe("?t=5");
    await settle();
    expect(tab.paths).toEqual(["/playlists", "/", "/watch/1?t=5"]);
    expect(visited).toEqual(["/watch/1", "/watch/1?t=5"]);
    await tab.press(-1);
    expect(router.location.pathname).toBe("/");
  });

  it("keeps a busy one open, with its entry", async () => {
    const { dialog, visited } = await open();
    const d = dialog();
    await settle();
    d.busy = true;
    await tab.press(-1);
    expect(d.open).toBe(true);
    // Not before the next touch: the browser would skip it.
    expect(tab.at).toBe(1);
    tab.touch();
    await settle();
    expect(tab.at).toBe(2);
    d.busy = false;
    await tab.press(-1);
    expect(d.open).toBe(false);
    expect(visited).toEqual([]);
  });

  it("makes no entry before the page is touched", async () => {
    await open();
    const { stack, visited } = tab.load();
    const d = appear(stack);
    await settle();
    expect(tab.entries.length).toBe(2);
    expect(stack.open).toBe(false);
    // Input the browser does not count (Escape) does not help.
    tab.navigator.userActivation.isActive = false;
    tab.touch();
    await settle();
    expect(tab.entries.length).toBe(2);
    tab.navigator.userActivation.isActive = true;
    tab.touch();
    await settle();
    expect(tab.entries.length).toBe(3);
    await tab.press(-1);
    expect(d.open).toBe(false);
    expect(visited).toEqual([]);
  });

  it("does not answer a dialog by leaving a page nobody touched", async () => {
    await open();
    const { stack, visited } = tab.load();
    const d = appear(stack);
    await settle();
    await tab.press(-1);
    expect(visited).toEqual(["/playlists"]);
    expect(d.open).toBe(true);
  });

  it("does not take over a spent entry for one that waits for its own", async () => {
    const { dialog, router, stack, visited } = await open();
    dialog();
    await settle();
    await tab.press(-1);
    const waiting = appear(stack);
    router.replace("/?q=cedar");
    await settle();
    visited.length = 0;
    await tab.press(1);
    expect(tab.paths[tab.at]).toBe("/?q=cedar");
    expect(visited).toEqual([]);
    expect(waiting.open).toBe(true);
  });

  it("keeps Forward for a panel that is back with its page", async () => {
    const { dialog, router, stack, visited } = await open();
    const shown = dialog();
    await settle();
    router.push("/watch/1");
    shown.remove();
    await settle();
    await tab.press(-1);
    const panel = appear(stack);
    await settle();
    visited.length = 0;
    await tab.press(1);
    expect(visited).toEqual(["/watch/1"]);
    expect(panel.open).toBe(true);
  });

  it("carries an address replaced under a dialog to the page's entry", async () => {
    const { dialog, router } = await open();
    const d = dialog();
    await settle();
    router.replace("/?q=cedar");
    d.remove();
    await settle();
    expect(tab.paths.slice(0, tab.at + 1)).toEqual(["/playlists", "/?q=cedar"]);
    expect(router.location.search).toBe("?q=cedar");
  });

  it("does so when the page is returned to from one the dialog opened", async () => {
    const { dialog, router, visited } = await open();
    const d = dialog();
    await settle();
    router.replace("/?q=cedar");
    router.push("/settings");
    d.remove();
    await settle();
    visited.length = 0;
    await tab.press(-1);
    expect(visited).toEqual(["/?q=cedar"]);
    expect(tab.paths).toEqual(["/playlists", "/?q=cedar", "/settings"]);
  });

  it("keeps a panel that stays from page to page on top", async () => {
    const { dialog, router, visited } = await open();
    const panel = dialog();
    await settle();
    router.push("/history");
    await settle();
    await tab.press(-1);
    expect(panel.open).toBe(false);
    expect(visited).toEqual(["/history"]);
    await tab.press(-1);
    expect(visited).toEqual(["/history", "/"]);
  });

  it("steps off a dialog's entry after a reload", async () => {
    const { dialog, router: before } = await open();
    dialog();
    await settle();
    before.replace("/?q=cedar");
    expect(tab.at).toBe(2);
    const { router, visited } = tab.load();
    await settle();
    expect(tab.at).toBe(1);
    expect(tab.paths[1]).toBe("/?q=cedar");
    expect(router.location.search).toBe("?q=cedar");
    await tab.press(-1);
    expect(visited).toEqual(["/playlists"]);
  });

  it("follows a Back pressed while it goes back itself", async () => {
    const { dialog, visited } = await open();
    const d = dialog();
    await settle();
    d.remove();
    await vi.advanceTimersByTimeAsync(5);
    // Both at once: the browser reports only where it ended up.
    tab.at -= 1;
    await settle();
    expect(tab.paths[tab.at]).toBe("/playlists");
    expect(visited).toEqual(["/playlists"]);
  });

  it("passes on entries made outside the router, each as a page", async () => {
    const { visited } = await open();
    for (const hash of ["#one", "#two"]) {
      tab.history.pushState({} as never, "", `/${hash}`);
      tab.history.go(0);
      await settle();
    }
    expect(visited).toEqual(["/", "/"]);
  });

  it("does not hold the router up when a move never arrives", async () => {
    const { dialog, router } = await open();
    const d = dialog();
    await settle();
    tab.stuck = true;
    d.remove();
    await vi.advanceTimersByTimeAsync(5);
    router.push("/history");
    await vi.advanceTimersByTimeAsync(3100);
    expect(tab.paths[tab.at]).toBe("/history");
    router.push("/settings");
    expect(tab.paths[tab.at]).toBe("/settings");
  });

  it("leaves the page scrolled as it is", async () => {
    const { dialog } = await open();
    dialog();
    await settle();
    tab.scrollY = 200;
    tab.history.go(-1);
    // The browser goes back to where the page was when the dialog opened.
    tab.listeners.push(() => (tab.scrollY = 0));
    await settle();
    expect(tab.scrollY).toBe(200);
  });

  it("returns to where a page was left under a panel", async () => {
    const { dialog, router } = await open();
    const panel = dialog();
    await settle();
    tab.scrollY = 200;
    router.push("/watch/1");
    panel.remove();
    tab.scrollY = 0;
    // The browser goes back to where the page was when the panel opened.
    tab.listeners.push(() => (tab.scrollY = 50));
    await tab.press(-1);
    expect(tab.scrollY).toBe(200);
    // Left the usual way, it is the browser's to put back.
    router.push("/watch/2");
    await tab.press(-1);
    expect(tab.scrollY).toBe(50);
  });
});
