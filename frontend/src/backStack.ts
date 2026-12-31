/**
 * Back closes what is open over the page before it leaves the page, as phones
 * do it, for everything that registers here (`hooks/useBackToClose`).
 *
 * Every open layer (dialog, sheet, panel) has a history entry of its own above
 * its page's: the same address and router state, plus how many layers are open
 * there. Back onto a lower number closes the layers above it. A layer closed
 * any other way takes its entry along (we go back over it), and a page opened
 * from a layer takes the layer's entry. (Of two layers open together one entry
 * stays, which only Forward meets: ADR 0065.)
 *
 * A layer gets its entry only once the person has touched the page since it
 * loaded or since the browser went back. Browsers skip an entry made without
 * that when their Back button is pressed, and Chrome skips every page of the
 * app before it too, so Back would leave Horde.
 *
 * The router must not see any of this, or closing a dialog would count as a
 * navigation. It is given `window` below instead of the real one: that keeps
 * our own moves from it, and holds its navigations for the moment one of our
 * moves is under way (`history.go` is asynchronous).
 */

/** The number of open layers a history entry stands for, in its state. */
const LAYERS = "layers";
/** A move of ours that never arrives must not hold the router up for good. */
const MOVE_TIMEOUT_MS = 3000;

/** Input that counts as a touch, if the browser takes it for one. */
const TOUCHES = ["mousedown", "pointerup", "keydown", "click"];

/** Closes the layer; `false` when it has to stay (it is busy). */
export type CloseLayer = () => void | false;

type State = Record<string, unknown> | null;

interface Navigation {
  state: State;
  url: string;
  replace: boolean;
}

const layersOf = (state: State): number => Number(state?.[LAYERS] ?? 0);
/** The router numbers its entries; ours have their page's number. One made
 *  outside the router (a `#` link) has none. */
const pageOf = (state: State): unknown => state?.idx;

function withLayers(state: State, count: number): State {
  if (count > 0) return { ...state, [LAYERS]: count };
  if (!state) return state;
  const page = { ...state };
  delete page[LAYERS];
  return page;
}

export class BackStack {
  /** What the router uses in place of `window`. */
  readonly window: Window;

  /** Open layers, the topmost last. */
  private layers: { close: CloseLayer }[] = [];
  /** How many of them the entry we are on stands for. */
  private raised = 0;
  /** The page was touched since it loaded or the browser went back. */
  private touched = false;
  private page: unknown;
  private router: ((event: PopStateEvent) => void) | null = null;
  private syncing: ReturnType<typeof setTimeout> | null = null;
  /** Set from our own `history.go` until it arrives. */
  private moving: ReturnType<typeof setTimeout> | null = null;
  /** Go back a page as soon as the closed layers' entries are gone. */
  private leaving = false;
  /** Where the router went meanwhile, to do once it has. */
  private held: Navigation[] = [];
  /** Addresses replaced over open layers, by page: the entries below, down to
   *  the page's own, still have the old one. */
  private replaced = new Map<unknown, Navigation>();
  /** Where a page was scrolled to when it was left from a layer: the browser
   *  goes back to where it was when the layer opened. */
  private left = new Map<unknown, [x: number, y: number]>();

  constructor(private readonly real: Window) {
    const { state } = real.history;
    this.page = pageOf(state);
    real.addEventListener("popstate", this.onPop);
    for (const type of TOUCHES)
      real.addEventListener(type, this.onTouch, { capture: true });
    this.window = this.routerWindow();
    // A reload with a layer open: it is gone, its entry is not.
    if (layersOf(state) > 0) {
      this.replaced.set(this.page, {
        state: withLayers(state, 0),
        url: real.location.href,
        replace: true,
      });
      this.sync();
    }
  }

  /** Whether Back would close something. */
  get open(): boolean {
    return this.raised > 0;
  }

  /** Whether there is a page of Horde before this one (the router numbers
   *  its entries from 0, where the person came in). */
  get canGoBack(): boolean {
    return Number(pageOf(this.window.history.state as State) ?? 0) > 0;
  }

  /** The Back that a closing layer held up, once its question is answered. */
  leave() {
    this.leaving = true;
    this.sync();
  }

  /** Put a layer on top. Returns what to call when it is gone. */
  add(close: CloseLayer): () => void {
    const layer = { close };
    this.layers.push(layer);
    // Before anyone can press Back on it, but once a dialog that made room
    // for this one is gone too.
    queueMicrotask(() => this.raise());
    return () => {
      this.layers = this.layers.filter((l) => l !== layer);
      this.sync();
    };
  }

  /**
   * Make the entries match the open layers, once the current event is over: a
   * dialog that opens another, or closes and leaves the page, is one change.
   */
  private sync() {
    this.syncing ??= setTimeout(() => {
      this.syncing = null;
      this.raise();
      this.lower();
      if (!this.leaving || this.moving) return;
      this.leaving = false;
      if (!this.open && this.canGoBack) this.real.history.go(-1);
    }, 0);
  }

  private onTouch = () => {
    if (this.touched) return;
    // Escape, say, is no input to the browser.
    if (this.real.navigator.userActivation?.isActive === false) return;
    this.touched = true;
    this.raise();
  };

  /** Entries for the layers that have none. */
  private raise() {
    if (this.moving || !this.touched) return; // see `arrive`, `onTouch`
    const { history } = this.real;
    for (let n = layersOf(history.state) + 1; n <= this.layers.length; n += 1)
      history.pushState(withLayers(history.state, n), "");
    this.raised = layersOf(history.state);
  }

  /** Back over the entries of layers that are gone. */
  private lower() {
    const { history } = this.real;
    const wanted = Math.min(this.layers.length, this.raised);
    const current = layersOf(history.state);
    if (this.moving || current <= wanted) return;
    this.moving = setTimeout(() => {
      // There was nothing to go back to: the entry is the page's own.
      this.moving = null;
      history.replaceState(withLayers(history.state, wanted), "");
      this.arrive();
    }, MOVE_TIMEOUT_MS);
    history.go(wanted - current);
  }

  private onPop = (event: PopStateEvent) => {
    const state = this.real.history.state as State;
    if (this.moving) {
      clearTimeout(this.moving);
      this.moving = null;
      if (this.held.length > 0 || pageOf(state) === this.page) {
        if (this.held.length === 0) this.keepScroll();
        this.arrive();
        return;
      }
      // Back was pressed at the same moment, and this is where that led.
    }
    this.touched = false;
    // One without an entry yet is not what Back was for: it stays, or goes
    // with its page.
    const raised = Math.min(this.raised, layersOf(state));
    let gone = this.raised - raised;
    this.raised = raised;
    for (; gone > 0 && this.layers.length > 0; gone -= 1) {
      const top = this.layers.pop()!;
      if (top.close() === false) {
        this.layers.push(top);
        break;
      }
    }
    const page = pageOf(state);
    const samePage = page !== undefined && page === this.page;
    this.page = page;
    this.replaceBelow();
    if (!samePage) this.router?.(event);
    if (samePage || this.left.has(page)) this.keepScroll();
    // Forward onto the entry of a closed one returns from it. One that had to
    // stay gets its entry back at the next touch.
    this.sync();
  };

  private arrive() {
    this.raised = layersOf(this.real.history.state);
    this.replaceBelow();
    const held = this.held;
    this.held = [];
    held.forEach((n) => this.navigate(n));
    this.sync();
  }

  private replaceBelow() {
    const { history } = this.real;
    const page = pageOf(history.state);
    const to = this.replaced.get(page);
    if (!to) return;
    const count = layersOf(history.state);
    history.replaceState(withLayers(to.state, count), "", to.url);
    if (count === 0) this.replaced.delete(page);
  }

  /** The browser scrolls to where the page was when the layer opened, but the
   *  page can be scrolled under a panel: leave it where it is, or was left. */
  private keepScroll() {
    const { scrollX, scrollY, history } = this.real;
    const [x, y] = this.left.get(this.page) ?? [scrollX, scrollY];
    if (layersOf(history.state) === 0) this.left.delete(this.page);
    this.real.requestAnimationFrame(() => {
      if (this.real.scrollY !== y) this.real.scrollTo(x, y);
    });
  }

  /** The router's push or replace. */
  private navigate(to: Navigation) {
    const { history, scrollX, scrollY } = this.real;
    const count = layersOf(history.state);
    const from = this.page;
    this.page = pageOf(to.state);
    if (!to.replace) {
      // The entries of a page that was here before are gone.
      this.replaced.delete(this.page);
      this.left.delete(this.page);
      // (One that was held is here for the second time.)
      if (count > 0 && from !== this.page)
        this.left.set(from, [scrollX, scrollY]);
    }
    if (this.moving) {
      this.held.push(to);
      return;
    }
    if (to.replace) {
      history.replaceState(withLayers(to.state, count), "", to.url);
      if (count > 0) this.replaced.set(this.page, to);
      return;
    }
    // From a layer: its entry becomes the new page's.
    if (count > 0) history.replaceState(to.state, "", to.url);
    else history.pushState(to.state, "", to.url);
    this.raised = 0;
    // Layers that stay open (Ask) are over the new page now.
    this.sync();
  }

  private routerWindow(): Window {
    const { real } = this;
    const held = (): Navigation | undefined => this.held[this.held.length - 1];
    const router = {
      document: real.document,
      get location() {
        const to = held();
        return to ? new URL(to.url, real.location.href) : real.location;
      },
      history: {
        get state() {
          return held()?.state ?? (real.history.state as State);
        },
        pushState: (state: State, _title: string, url: string) =>
          this.navigate({ state, url, replace: false }),
        replaceState: (state: State, _title: string, url?: string) =>
          this.navigate({
            state,
            url: url ?? real.location.href,
            replace: true,
          }),
        go: (delta: number) => real.history.go(delta),
      },
      addEventListener: (
        _type: "popstate",
        listener: (event: PopStateEvent) => void
      ) => {
        this.router = listener;
      },
      removeEventListener: () => {
        this.router = null;
      },
    };
    // The part of `window` a browser router uses.
    return router as unknown as Window;
  }
}
