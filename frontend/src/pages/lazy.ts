import { lazy } from "react";

/**
 * Route-level code splitting. Library stays in the main bundle because it is
 * the landing page; everything else loads on first visit. Wrap usages in
 * <Suspense>.
 */
export const History = lazy(() => import("./History"));
export const Download = lazy(() => import("./Download"));
export const Import = lazy(() => import("./Import"));
const loadWatch = () => import("./Watch");
export const Watch = lazy(loadWatch);
export const Settings = lazy(() => import("./Settings"));
export const Account = lazy(() => import("./Account"));
export const Setup = lazy(() => import("./Setup"));
export const Playlists = lazy(() => import("./Playlists"));
export const Subscriptions = lazy(() => import("./Subscriptions"));
export const OfflinePage = lazy(() => import("./Offline"));
export const NotFound = lazy(() => import("./NotFound"));
export const ServerLog = lazy(() => import("./ServerLog"));

/**
 * Fetch the watch page's code once the app is idle, so the first video opened
 * from a card grows into the player instead of waiting on the download
 * (components/watchMorph.ts waits at most 300ms for the player).
 */
export function preloadWatchWhenIdle(): () => void {
  // Older Safari has no requestIdleCallback.
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(() => void loadWatch());
    return () => window.cancelIdleCallback(id);
  }
  const id = setTimeout(() => void loadWatch(), 2000);
  return () => clearTimeout(id);
}
