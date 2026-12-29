# 0066: Horde under a path of a shared address

Status: Accepted.

## Context

A reverse proxy can give each app a path of one name (`example.com/horde`). Horde's page asked for `/assets/…`, `/api/…` and `/wiki/…`, which there belong to nobody, so people rewrote its HTML and scripts in the proxy, and that never covered everything (requests made by scripts, stream manifests, the service worker). The image holds one built frontend, so the path cannot be decided when it is built.

## Decision

- **One setting, `HORDE_BASE_PATH`, read at start; empty by default.** Not the path of `HORDE_PUBLIC_URL`: that address is for links in notifications, and an install that has a path in it today would change on an update.
- **Inside, every path stays as it was.** `BasePathMiddleware`, outermost, takes the prefix off a request, so routing, sign-in rules, limits and logs do not know about it. A request without the prefix is answered the same: proxies that take it off themselves, health checks and Horde's own port go on working. (The session cookie has the prefix as its path, so a browser is signed in under the prefix only. Of two session cookies the first counts, the one for the longest path.)
- **What leaves for the browser gets the prefix where it leaves**: links in `index.html` and `manifest.json`, redirects, the cookies' path, media links in a DASH manifest, notification links. JSON answers keep paths without it.
- **The page names the prefix in a `<meta>`**, and the frontend adds it in one function, `withBase` (`frontend/src/basePath.ts`), to everything the browser itself asks for. The router has it as its `basename`. `withoutBase` is for reading `window.location`. Built scripts and styles find each other relative to themselves (`renderBuiltUrl`).
- **The service worker** has the prefix written into it by the server, which makes it a new file when the setting changes. One that finds itself at another path than that was left behind by a move: it ends itself and loads its pages again. Before, it would have answered for its old place from its cache for good, and for every app at the address if that was the root. When the proxy no longer sends that script to Horde either, the page itself steps aside (`giveWay()` in `basePath.ts`): something answers that is not Horde, and the address holds the page of another site, or of a Horde with another path. It stays when no page answers, since Horde may just be down and offline videos need the worker.
- **The first part of the path cannot be one of Horde's own** (`/api`, `/watch`, …), so a path with the prefix is never taken for one without it.
- **No HSTS under a path.** It would apply to the whole name and all its ports, which are not Horde's to decide about.

- **A mismatch explains itself.** When the proxy and Horde do not agree on the path, the page's scripts are not found and nothing of the app can say so. The page carries a line in its styles that shows while `#root` has stayed empty for eight seconds. At the root it is there only for addresses that are none of the app's.
- **Cookies from before a move** hold for the whole address. `GET /api/auth/state`, which every page load asks for, sets them again for the path and ends the old ones.

## Consequences

- With the setting empty nothing changes: the built page is the same, and `withBase` returns what it was given.
- A path given to the browser without `withBase` works at the root and fails under a prefix, where few would notice. `basePath.test.ts` looks for such places in the source, and `base-path.spec.ts` runs the app behind a proxy that fails the test for any request outside the path.
- Apps that share a name share an origin: no path keeps them apart in the browser. The [guide](../ops/remote-access.md#base-path) says so and recommends a name for Horde.
- Not done: `<base href>`, which would have changed what every relative link and SVG reference on the page means; a build per path, which would have cost those users the published image.
