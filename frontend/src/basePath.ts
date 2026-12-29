/**
 * The path Horde has at a shared address (`HORDE_BASE_PATH=/horde`), or "" at
 * the root. The server names it in the page and takes it off every request.
 *
 * In the app, paths go without it: the router adds it to its links and takes it
 * off what `useLocation` gives. Everything the browser itself asks for (a fetch,
 * an image, a plain link to the wiki) goes through `withBase`, and what is read
 * from `window.location` through `withoutBase`.
 */
export const BASE_PATH: string =
  (typeof document !== "undefined" &&
    document.querySelector<HTMLMetaElement>('meta[name="horde-base-path"]')
      ?.content) ||
  "";

/**
 * The address the browser needs for one of Horde's own paths. Other addresses
 * (`https:`, `blob:`, `data:`) stay as they are, and so does a path that has the
 * prefix already: the server allows no base path that starts like one of ours.
 */
export function withBase(path: string, base = BASE_PATH): string {
  if (!base || !path.startsWith("/") || path.startsWith("//")) return path;
  return isUnder(path, base) ? path : base + path;
}

/** A path of `window.location` as the app knows it. */
export function withoutBase(path: string, base = BASE_PATH): string {
  return base && isUnder(path, base) ? path.slice(base.length) || "/" : path;
}

function isUnder(path: string, base: string): boolean {
  return path.startsWith(base) && /^([/?#]|$)/.test(path.slice(base.length));
}

/** What Horde's worker at the root keeps in its cache `horde-sw-meta` (sw.ts). */
const ROOT_WORKER = "/__horde-shell-versions";

/**
 * Horde was opened without its base path: on its own port, say, past the proxy.
 * Every path works under both there, but the app lives at one. Returns true when
 * the browser is on its way to it.
 */
export function moveUnderBase(base = BASE_PATH, win: Window = window): boolean {
  const { pathname, search, hash } = win.location;
  if (!base) return false;
  if (isUnder(pathname, base)) void leaveRootWorker(win, true);
  if (pathname === base) {
    // Only pages below it belong to the service worker and the cookies.
    win.history.replaceState(win.history.state, "", `${base}/${search}${hash}`);
    return false;
  }
  if (isUnder(pathname, base)) return false;
  // Some proxies take "/Horde/" for "/horde/" too. The app has one spelling.
  const rest = isUnder(pathname.toLowerCase(), base.toLowerCase())
    ? pathname.slice(base.length)
    : pathname;
  void leaveRootWorker(win).finally(() =>
    win.location.replace(base + rest + search + hash)
  );
  return true;
}

/**
 * A service worker from before the base path was set still answers for the whole
 * address. It ends itself once it finds its new script (sw.ts), unless the
 * proxy sends `/sw.js` elsewhere now. A page that came from the root shows that
 * Horde is what is there; under the base path, `check` that the worker is
 * Horde's and not that of another app at the root.
 */
async function leaveRootWorker(win: Window, check = false): Promise<void> {
  try {
    if (check && !(await win.caches?.match(ROOT_WORKER))) return;
    const found = await win.navigator.serviceWorker?.getRegistrations();
    const root = `${win.location.origin}/`;
    await Promise.all(
      (found ?? []).filter((r) => r.scope === root).map((r) => r.unregister())
    );
    await (await win.caches?.open("horde-sw-meta"))?.delete(ROOT_WORKER);
  } catch (err) {
    console.warn("Could not remove the old service worker", err);
  }
}
