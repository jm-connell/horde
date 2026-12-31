import {
  Navigate,
  Route,
  Routes,
  useLocation,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { Suspense, useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { applyPageId } from "./customCss";
import Library from "./pages/Library";
import {
  Account,
  Download,
  History,
  Import,
  NotFound,
  OfflinePage,
  Playlists,
  ServerLog,
  Settings,
  Subscriptions,
  Setup,
  Watch,
  preloadWatchWhenIdle,
} from "./pages/lazy";
import ErrorBoundary from "./components/ErrorBoundary";
import ConnectionTag from "./components/ConnectionTag";
import SkipLink from "./components/SkipLink";
import TopNav from "./components/TopNav";
import AppFooter from "./components/AppFooter";
import BackgroundEffect from "./components/BackgroundEffect";
import BottomTabBar from "./components/BottomTabBar";
import EdgeSwipeBack from "./components/EdgeSwipeBack";
import PullToRefresh from "./components/PullToRefresh";
import LoadingIndicator from "./components/LoadingIndicator";
import OverlayScrollThumb from "./components/OverlayScrollThumb";
import {
  PlaybackProvider,
  usePlaybackSession,
} from "./context/PlaybackContext";
import { DownloadProvider } from "./context/DownloadContext";
import OfflineUnlockSetup from "./components/OfflineUnlockSetup";
import { ImportUploadProvider } from "./context/ImportUploadContext";
import { ConfirmProvider } from "./context/ConfirmContext";
import { ReauthProvider } from "./context/ReauthContext";
import { ToastProvider } from "./context/ToastContext";
import { SearchProvider } from "./context/SearchContext";
import { HomeResetProvider } from "./context/HomeResetContext";
import { HelpChatHost, HelpChatProvider } from "./context/HelpChatContext";
import { useApplySettings, useSetupGate } from "./hooks/useSettings";
import { useOfflineQuotaToast } from "./hooks/useOfflineQuotaToast";
import { usePageTitle } from "./hooks/usePageTitle";
import { useServiceWorkerUpdate } from "./hooks/useServiceWorkerUpdate";
import RequirePermission from "./components/auth/RequirePermission";
import { KeepLoginLook } from "./components/auth/LoginLook";
import CustomCssOffNotice from "./components/CustomCssOffNotice";
import RestoreFinishedDialog from "./components/RestoreFinishedDialog";
import { AuthGate, AuthProvider, useAuth } from "./context/AuthContext";
import { createQueryClient } from "./queries/client";

/** Back-compat: `/playlists/:id` → `/playlists?open=:id` */
function PlaylistOpenRedirect() {
  const { id } = useParams();
  return (
    <Navigate
      to={id ? `/playlists?open=${encodeURIComponent(id)}` : "/playlists"}
      replace
    />
  );
}

/** Back-compat: /preview?url=&channel= → /watch?url=&channel= */
function PreviewRedirect() {
  const [params] = useSearchParams();
  const qs = new URLSearchParams();
  const url = params.get("url");
  const channel = params.get("channel");
  if (url) qs.set("url", url);
  if (channel) qs.set("channel", channel);
  const search = qs.toString();
  return <Navigate to={search ? `/watch?${search}` : "/"} replace />;
}

/** Users moved from Settings to Account settings; keep old links working. */
function SettingsRoute() {
  const [params] = useSearchParams();
  if (params.get("tab") === "users") return <Navigate to="/account" replace />;
  return <Settings />;
}

function AppRoutes() {
  const location = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  usePageTitle();

  useEffect(() => {
    applyPageId(location.pathname);
  }, [location.pathname]);

  useEffect(() => {
    const el = mainRef.current;
    if (!el) return;
    el.classList.remove("page-shell--animate");
    // Force reflow so the fade can restart on navigation.
    void el.offsetWidth;
    el.classList.add("page-shell--animate");
  }, [location.pathname]);

  return (
    <main
      ref={mainRef}
      id="content"
      tabIndex={-1}
      data-horde="main"
      className="page-shell relative outline-hidden z-10 mx-auto w-full max-w-[1920px] px-3 py-6 md:px-6"
    >
      {/* A render error stays inside <main> so the nav still works, and
          resets on navigation. Lazy routes suspend here until their chunk
          arrives (a failed chunk fetch throws into the boundary). */}
      <CustomCssOffNotice />
      <ErrorBoundary scope="route" resetKey={location.key}>
        <Suspense fallback={<LoadingIndicator label="Loading" />}>
          <Routes>
            <Route path="/" element={<Library />} />
            <Route path="/history" element={<History />} />
            <Route path="/offline" element={<OfflinePage />} />
            <Route
              path="/download"
              element={
                <RequirePermission permission="download">
                  <Download />
                </RequirePermission>
              }
            />
            <Route path="/playlists" element={<Playlists />} />
            <Route path="/subscriptions" element={<Subscriptions />} />
            <Route path="/playlists/:id" element={<PlaylistOpenRedirect />} />
            <Route
              path="/import"
              element={
                <RequirePermission permission="download">
                  <Import />
                </RequirePermission>
              }
            />
            <Route path="/review" element={<Navigate to="/import" replace />} />
            <Route path="/settings" element={<SettingsRoute />} />
            <Route
              path="/logs"
              element={
                <RequirePermission permission="admin">
                  <ServerLog />
                </RequirePermission>
              }
            />
            <Route path="/account" element={<Account />} />
            <Route path="/setup" element={<Navigate to="/" replace />} />
            <Route path="/watch/:id" element={<Watch />} />
            <Route path="/watch" element={<Watch />} />
            <Route path="/preview" element={<PreviewRedirect />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </main>
  );
}

/** The menu, the page and what floats over it: out of reach for Tab and screen
 *  readers while the player covers all of it (fit window). */
function PageUnderPlayer({ children }: { children: React.ReactNode }) {
  const { mode, current, stream } = usePlaybackSession();
  return (
    // A column so the footer sits at the bottom of short pages.
    <div
      inert={mode === "windowed" && Boolean(current || stream)}
      className="relative flex min-h-full flex-col overflow-x-hidden"
    >
      {children}
    </div>
  );
}

function AppShell() {
  useApplySettings();
  useServiceWorkerUpdate();
  useOfflineQuotaToast();
  const { ready, completed } = useSetupGate();
  const { isAdmin, offlineAs } = useAuth();
  useEffect(() => preloadWatchWhenIdle(), []);

  if (!ready) {
    return (
      <div className="relative min-h-full overflow-x-hidden">
        <BackgroundEffect />
        {/* Boot can stall on a bad connection: surface the offline offer. */}
        <ConnectionTag floating />
        <LoadingIndicator label="Loading" />
      </div>
    );
  }

  if (!completed && !isAdmin) {
    return (
      <div className="relative min-h-full overflow-x-hidden">
        <BackgroundEffect />
        <main className="relative z-10 mx-auto max-w-md px-4 py-24 text-center">
          <h1 className="mb-2 text-xl font-semibold text-gray-100">
            Setup isn’t finished
          </h1>
          <p className="text-sm text-gray-400">
            An administrator needs to finish setting up Horde before it can be
            used. Please ask them, then reload this page.
          </p>
        </main>
      </div>
    );
  }

  if (!completed) {
    return (
      <div className="relative min-h-full overflow-x-hidden">
        <BackgroundEffect />
        <main className="relative z-10">
          <ErrorBoundary scope="setup">
            <Suspense fallback={<LoadingIndicator label="Loading" />}>
              <Routes>
                <Route path="/setup" element={<Setup />} />
                <Route path="*" element={<Navigate to="/setup" replace />} />
              </Routes>
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
    );
  }

  return (
    <PageUnderPlayer>
      <SkipLink />
      <BackgroundEffect />
      {/* An account unlocked with no connection shows preferences the
          server has not confirmed as its own: not a sign-in to remember. */}
      {offlineAs === null && <KeepLoginLook />}
      <TopNav />
      <HideOutsideLinks />
      <AppRoutes />
      <AppFooter />
      <BottomTabBar />
      <HelpChatHost />
      {isAdmin && <RestoreFinishedDialog />}
      <EdgeSwipeBack />
      <PullToRefresh />
    </PageUnderPlayer>
  );
}

/** Parental controls: tells index.css to leave out what links to other sites, and
 *  to the wiki, which does. */
function HideOutsideLinks() {
  const hidden = useAuth().user?.hide_youtube_links ?? false;
  useLayoutEffect(() => {
    document.documentElement.toggleAttribute("data-no-way-out", hidden);
  }, [hidden]);
  return null;
}

/**
 * Everything below the sign-in gate belongs to one account: the query cache
 * (watch history, downloads, permissions) and the providers that hold state
 * derived from it. A different user gets a new client and a remounted subtree
 * in the same commit, so nothing rendered or observed can read the previous
 * user's data; the old client is cleared when it is dropped. So does one whom
 * parental controls now hide comments from: they are in lists and search results
 * too, and a refresh that fails would leave them there.
 */
function UserScope({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const scope = user
    ? `${user.id}${user.hide_comments ? " without comments" : ""}`
    : "anon";
  // eslint-disable-next-line react-hooks/exhaustive-deps -- a new scope must get a new client even though the factory does not read it
  const queryClient = useMemo(() => createQueryClient(), [scope]);
  useEffect(() => () => queryClient.clear(), [queryClient]);
  // Promoted or demoted in place, or given other channels to watch: what the
  // server answers depends on it (members get trimmed settings and status), so
  // nothing cached under the old role may be shown. A layout effect, so it runs
  // before the screens' own effects read the cache in the same commit.
  const role = user
    ? JSON.stringify([
        user.is_admin,
        [...user.permissions].sort(),
        user.allowed_channels ?? null,
      ])
    : "";
  const lastRole = useRef(role);
  useLayoutEffect(() => {
    if (lastRole.current === role) return;
    lastRole.current = role;
    void queryClient.invalidateQueries();
  }, [role, queryClient]);
  return (
    <QueryClientProvider key={scope} client={queryClient}>
      {children}
    </QueryClientProvider>
  );
}

export default function App() {
  return (
    <ErrorBoundary scope="app" fullPage>
      <ToastProvider>
        <ConfirmProvider>
          <AuthProvider>
            <ReauthProvider>
              <AuthGate>
                <UserScope>
                  <DownloadProvider>
                    <ImportUploadProvider>
                      <SearchProvider>
                        <HomeResetProvider>
                          <PlaybackProvider>
                            <HelpChatProvider>
                              <AppShell />
                              <OfflineUnlockSetup />
                              <OverlayScrollThumb viewport />
                            </HelpChatProvider>
                          </PlaybackProvider>
                        </HomeResetProvider>
                      </SearchProvider>
                    </ImportUploadProvider>
                  </DownloadProvider>
                </UserScope>
              </AuthGate>
            </ReauthProvider>
          </AuthProvider>
        </ConfirmProvider>
      </ToastProvider>
    </ErrorBoundary>
  );
}
