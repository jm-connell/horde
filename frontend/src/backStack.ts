/**
 * Back closes what is open over the page before it leaves the page, as phones
 * do it, for everything that registers here (`hooks/useBackToClose`).
 *
 * Every open layer (dialog, sheet, panel) has a history entry of its own above
 * its page's: the same address and router state, plus how many layers are open
 * there. Back onto a lower number closes the layers above it. A layer closed
 * any other way takes its entry along (we go back over it), and a page opened
 * from a layer takes the layer's entry, so there is never one left over.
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
  private page: unknown;
  private router: ((event: PopStateEvent) => void) | null = null;
  private syncing: ReturnType<typeof setTimeout> | null = null;
  /** Set from our own `history.go` until it arrives. */
  private moving: ReturnType<typeof setTimeout> | null = null;
  /** Where the router went meanwhile, to do once it has. */
  private held: Navigation[] = [];
  /** Addresses replaced over open layers, by page: the entries below, down to
   *  the page's own, still have the old one. */
  private replaced = new Map<unknown, Navigation>();

  constructor(private readonly real: Window) {
    const { state } = real.history;
    this.page = pageOf(state);
    real.addEventListener("popstate", this.onPop);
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
    return this.layers.length > 0;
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
    }, 0);
  }

  /** Entries for the layers that have none. */
  private raise() {
    if (this.moving) return; // `arrive` syncs
    const { history } = this.real;
    for (let n = layersOf(history.state) + 1; n <= this.layers.length; n += 1)
      history.pushState(withLayers(history.state, n), "");
  }

  /** Back over the entries of layers that are gone. */
  private lower() {
    const { history } = this.real;
    const wanted = this.layers.length;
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
    const wanted = layersOf(state);
    while (this.layers.length > wanted) {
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
    if (samePage) this.keepScroll();
    else this.router?.(event);
    // One that had to stay gets its entry back; Forward onto the entry of a
    // closed one returns from it.
    this.sync();
  };

  private arrive() {
    this.replaceBelow();
    const held = this.held;
    this.held = [];
    held.forEach((n) => this.navigate(n));
    this.sync();
  }

  private replaceBelow() {
    const { history } = this.real;
    const to = this.replaced.get(pageOf(history.state));
    if (!to) return;
    const count = layersOf(history.state);
    history.replaceState(withLayers(to.state, count), "", to.url);
    if (count === 0) this.replaced.delete(this.page);
  }

  /** The browser scrolls to where the page was when the layer opened, but the
   *  page can be scrolled under a panel: leave it where it is. */
  private keepScroll() {
    const { scrollX, scrollY } = this.real;
    this.real.requestAnimationFrame(() => {
      if (this.real.scrollY !== scrollY) this.real.scrollTo(scrollX, scrollY);
    });
  }

  /** The router's push or replace. */
  private navigate(to: Navigation) {
    this.page = pageOf(to.state);
    if (this.moving) {
      this.held.push(to);
      return;
    }
    const { history } = this.real;
    const count = layersOf(history.state);
    if (to.replace) {
      history.replaceState(withLayers(to.state, count), "", to.url);
      if (count > 0) this.replaced.set(this.page, to);
      return;
    }
    this.replaced.delete(this.page); // a page that was here before
    // From a layer: its entry becomes the new page's.
    if (count > 0) history.replaceState(to.state, "", to.url);
    else history.pushState(to.state, "", to.url);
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
