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

/**
 * Horde was opened without its base path: on its own port, say, past the proxy.
 * Every path works under both there, but the app lives at one. Returns true when
 * the browser is on its way to it.
 */
export function moveUnderBase(base = BASE_PATH, win: Window = window): boolean {
  const { pathname, search, hash } = win.location;
  if (!base) return false;
  if (pathname === base) {
    // Only pages below it belong to the service worker and the cookies.
    win.history.replaceState(win.history.state, "", `${base}/${search}${hash}`);
    return false;
  }
  if (isUnder(pathname, base)) return false;
  void leaveRootWorker(win).finally(() =>
    win.location.replace(base + pathname + search + hash)
  );
  return true;
}

/**
 * A service worker from before the base path was set still answers for the whole
 * address. This page came from the root, so the one there is Horde's own.
 */
async function leaveRootWorker(win: Window): Promise<void> {
  try {
    const found = await win.navigator.serviceWorker?.getRegistrations();
    const root = `${win.location.origin}/`;
    await Promise.all(
      (found ?? []).filter((r) => r.scope === root).map((r) => r.unregister())
    );
  } catch (err) {
    console.warn("Could not remove the old service worker", err);
  }
}
