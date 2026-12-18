# 0049: A read-only monitoring token, not an API key for an account

Status: Accepted

## Context

Dashboards (a Homepage widget in another container, Grafana) and Prometheus want Horde's numbers, but every route that has them needs a browser session: sessions are cookie-only ([0003](0003-auth-model.md)), `/api/metrics` is for administrators and an anonymous `/api/health` answers three fields. Nothing headless could read stats.

Ways that were weighed:

- **Make `/api/metrics` or the full health public.** Anyone on the network could read queue and library internals, and the health snapshot names videos and addresses.
- **Per-account API keys.** A key would act as its user on every route: far more than a dashboard needs, and one more way into media and settings to secure. Horde has no other use for them.
- **A sign-in from the dashboard.** Homepage's `customapi` sends a fixed header; it cannot keep a session cookie alive.
- **One server-wide token that only reads aggregates.**

## Decision

- **One monitoring token per server**, made, rotated and revoked by an administrator (Settings → System → Monitoring, `/api/system/monitoring-token`). It is `hrd_mon_` plus 256 random bits; only its SHA-256 is stored (`monitoring_tokens`), with its first characters, when it was made and when it was last used. It is shown once.
- **It is not a user.** `AuthMiddleware` accepts it only as `Authorization: Bearer hrd_mon_...` (another bearer value counts as none), only for reads (the three routes answer GET), and only on `MONITORING_ROUTES` (`/api/stats/summary`, `/api/health`, `/api/metrics`). The request then has no `request.state.user`, only `request.state.monitor`, which the handlers of those routes read (`require_monitor_or_admin`). On any other route or method the header is not looked at, so the request is exactly as anonymous as one without it. It is never read from a query string.
- **What it reads holds no names.** The new `/api/stats/summary` is counts, sums and flags; `/api/health` gives it the member view (no titles, channels, addresses or error text).
- **Wrong tokens are throttled like failed sign-ins**, with the same `LoginLimiter` but its own instance keyed on the client address alone, so a dashboard's mistakes never use up the sign-in budget. The right token is always accepted, even from a throttled address: it is 256 random bits, so throttling guesses buys nothing, while refusing it would let a stale token elsewhere on the same Docker host (or every client behind an untrusted proxy) lock dashboards out. The comparison is constant time. Refusals are logged with path and address, never the token.

## Consequences

- A leaked token shows how big the library is and how busy the server is, until it is rotated. It cannot play, list or change anything.
- The host allowlist and CSRF middleware run before authentication and are unchanged: a dashboard reaching Horde as `host.docker.internal` needs that name in `HORDE_ALLOWED_HOSTS`.
- A route added to `MONITORING_ROUTES` must answer the token with aggregates only; the list is in `app/auth.py` and the tests (`test_monitoring_token.py`) pin which routes take the token.
- A request with a member's session cookie is that member; a token in the same request is not consulted.
- See [Monitoring](../ops/monitoring.md#token).
