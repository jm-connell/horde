# Internet exposure checklist

Horde is built for your own network, and the simplest safe way to use it from elsewhere is a VPN. This page is for the other case: you want to reach it from a phone on mobile data, or share it with family, through a public name and a login. It can be done; this is how to do it properly.

## Should you? {#should-you}

Prefer **a VPN** ([Tailscale or WireGuard](remote-access.md#tailscale)) when you can. Nothing is published, there is nothing to attack, and Chromecast still works on your LAN. Publish Horde only if that does not fit, and then do **all** of the following. The *Security* card in **Settings → System** shows which of them are in place (see [below](#checklist-card)).

## The list {#list}

1. **Create the administrator account first.** A fresh install lets whoever reaches it first create the administrator, so make the account on your own network (or through the proxy, before you tell anyone the name) and only then publish the port.
2. **TLS in front** ([HTTPS](#tls)). Never send passwords over plain HTTP across the internet.
3. **Trust the proxy, and only the proxy** ([`HORDE_TRUST_PROXY=1`](#proxy), plus `HORDE_TRUSTED_PROXIES` with your proxy's address), with Horde reachable only through it.
4. **List your public name** ([`HORDE_ALLOWED_HOSTS`](#hosts)).
5. **Two-factor authentication set up by every account, then required of everyone** (*Settings → System → Security → Require two-factor authentication → Everyone*, see [below](#two-step)). Have each person enroll **before** you open the port.
6. **Strong, unique passwords.** Horde accepts any non-empty password and only shows a strength meter: before exposing it, use a password manager and 16 characters or more.
7. **Rate-limit sign-in at the proxy too** ([examples](#rate-limit)).
8. **Keep updating** ([updates](#updates)).
9. **No `HORDE_AUTH_DISABLED`** ([why](#no-auth)) and **no `HORDE_ALLOW_PRIVATE_URLS`** ([why](#private-urls)).

## HTTPS {#tls}

Terminate TLS on a reverse proxy on the same host (or Docker network) and publish Horde only to it: `127.0.0.1:8686:8080` in Compose (see [Compose bind tip](remote-access.md#compose-bind-tip)). Once a request arrives over HTTPS Horde marks the session cookie `Secure` and sends `Strict-Transport-Security: max-age=31536000` (one year; no `includeSubDomains`, no `preload`; not at all [under a path](remote-access.md#base-path-limits), where the name is shared). Browsers then refuse to use the name over plain HTTP, so only switch this on when you mean to keep HTTPS working.

### Caddy

Caddy fetches and renews the certificate by itself:

```caddyfile
horde.example.com {
        encode zstd gzip
        reverse_proxy 127.0.0.1:8686
}
```

Caddy passes the original `Host`, and sets `X-Forwarded-For` and `X-Forwarded-Proto` itself. If Caddy runs in the Compose network use `reverse_proxy horde:8080`. Rate limiting is covered [below](#rate-limit).

### nginx

```nginx
# Sign-in is limited per address here as well (see "Rate-limit sign-in").
# $binary_remote_addr keys an IPv6 client by its whole address, not its /64.
limit_req_zone $binary_remote_addr zone=horde_auth:10m rate=10r/m;

server {
    listen 443 ssl;
    http2 on;   # nginx 1.25.1 or newer; before that write "listen 443 ssl http2;" instead
    server_name horde.example.com;

    ssl_certificate     /etc/letsencrypt/live/horde.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/horde.example.com/privkey.pem;

    # Uploads and imports can be large (HORDE_MAX_UPLOAD_GB).
    client_max_body_size 0;

    # Only the routes that take a password or a code: 10 a minute per address,
    # with a short burst; the rest is answered 429 before Horde sees it. Not the
    # rest of /api/auth/ (GET /api/auth/state is fetched all the time, so a
    # household behind one address would be turned away).
    location ~ ^/api/auth/(login|login/totp|forgot|reset|invite/accept|reauth)$ {
        limit_req zone=horde_auth burst=10 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8686;
        proxy_set_header Host              $http_host;   # with the port, if there is one
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        proxy_pass http://127.0.0.1:8686;
        proxy_set_header Host              $http_host;   # with the port, if there is one
        # $proxy_add_x_forwarded_for APPENDS the peer address: Horde reads the
        # right-most entry, never what the client claimed.
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # Live progress and AI replies are event streams.
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}

server {
    listen 80;
    server_name horde.example.com;
    return 301 https://$host$request_uri;
}
```

## Rate-limit sign-in at the proxy {#rate-limit}

Horde throttles failed sign-ins itself (per address, per name and per day, see [Passwords and sessions](authentication.md#passwords-and-sessions)), but that throttle lives inside the application, after the proxy has accepted the connection and Horde has spent a thread on the request. Limiting the sign-in routes at the proxy turns most of a flood away before it reaches Horde. Limit only the `POST`s that take a password or a code, `/api/auth/login`, `/api/auth/login/totp`, `/api/auth/forgot`, `/api/auth/reset`, `/api/auth/invite/accept` and `/api/auth/reauth`, and not all of `/api/auth/`: `GET /api/auth/state` is fetched constantly, and a household behind one address would hit the limit. nginx: the `limit_req_zone` and the `location ~ ^/api/auth/...` in the [config above](#nginx).

!!! warning "Under a path, the path goes in front"
    With [`HORDE_BASE_PATH=/horde`](remote-access.md#base-path) these rules match nothing until they name it, and would catch another app's `/api/auth/login`. For nginx, beside the `location /horde/` block:

    ```nginx
    location ~ ^/horde/api/auth/(login|login/totp|forgot|reset|invite/accept|reauth)$ {
        limit_req zone=horde_auth burst=10 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8686;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
    ```

    For Caddy, put `/horde` in front of each path in the matcher.

Caddy has no rate limiter in the standard build. Either add the third-party [`caddy-ratelimit`](https://github.com/mholt/caddy-ratelimit) module, which has to be **built into Caddy** (`xcaddy build --with github.com/mholt/caddy-ratelimit`; the stock binary and the distribution packages do not have it and stop with "unrecognized directive"), and limit the same paths. `rate_limit` is not one of Caddy's standard directives, so it either goes in a `route` block, as below, or needs `order rate_limit before basic_auth` in the global options block at the top of the Caddyfile:

```caddyfile
horde.example.com {
        encode zstd gzip
        route {
                rate_limit {
                        zone auth {
                                match {
                                        method POST
                                        path /api/auth/login /api/auth/login/totp /api/auth/forgot /api/auth/reset /api/auth/invite/accept /api/auth/reauth
                                }
                                key         {remote_host}
                                ipv6_prefix 64
                                events      10
                                window      1m
                        }
                }
                reverse_proxy 127.0.0.1:8686
        }
}
```

(`ipv6_prefix 64` counts an IPv6 client by its /64, like Horde does; drop that line if your plugin version does not know it.)

or run [fail2ban](https://www.fail2ban.org) on the access log and ban addresses that collect `401`/`429` answers from `/api/auth/` (Horde answers a wrong password 401 `invalid_credentials` and a throttled one 429 `rate_limited`). Either is a second layer: Horde stays safe without it, but a proxy limit also protects the server from the CPU cost of password hashing under a flood (Horde answers 503 `busy` when too many hashes are already running).

## The proxy: `HORDE_TRUST_PROXY=1` {#proxy}

Without it every visitor looks like the proxy's own address, so all sign-in attempts share one throttle, and Horde cannot tell the request was HTTPS. With it, Horde takes the client address from `X-Forwarded-For` (counted from the right; `HORDE_TRUSTED_PROXY_HOPS` if there are several proxies) and HTTPS from `X-Forwarded-Proto`. Set it **only** when a proxy you control is the only way to reach the port, and that proxy sets or appends these headers. See [Behind a reverse proxy](authentication.md#behind-a-reverse-proxy).

Also set `HORDE_TRUSTED_PROXIES` to your proxy's IP address or CIDR range (comma separated for several). Horde then believes the forwarded headers, and `HORDE_TRUSTED_USER_HEADER` if you use it, only from those addresses and ignores them from anyone else. It is strongly advised with `HORDE_AUTH_DISABLED=1`: without it, anyone who can reach port 8686 directly can send the user header.

## Allowed hosts: `HORDE_ALLOWED_HOSTS` {#hosts}

```text
HORDE_ALLOWED_HOSTS=horde.example.com
```

Requests for any other `Host` get HTTP 400, which stops an attacker's name from pointing at your server (DNS rebinding). Do not use `*` on an exposed server. Details: [Allowed hosts](security.md#allowed-hosts).

## Two-factor authentication {#two-step}

Passwords leak and get guessed; a code from an authenticator app on your phone makes either much less useful.

1. Each person sets it up in **Account settings → Two-factor authentication** (a QR code, then a first code, then ten single-use recovery codes to keep somewhere safe). See [Two-factor authentication](authentication.md#two-step-sign-in). **Do this for every account before you open the port.**
2. As administrator, set **Settings → System → Security → Require two-factor authentication** to **Everyone**. Accounts without it are taken to the setup screen at their next request and can do nothing else until it is done. *Administrators* limits that to admin accounts.

Why enroll first: an account that is required to enroll but has not yet is *trust on first use*. Whoever signs in with its password before its owner does gets the setup screen and attaches **their** authenticator, and the owner is the one locked out. So the requirement protects only the accounts that have already enrolled. While the requirement is on, the Security card lists the accounts that have not.

Keep the recovery codes: if you lose both the phone and the codes, run `docker exec -it horde python -m app.cli reset-2fa <username>` (or another administrator resets it under *Users*).

## Updates {#updates}

Turn on [update checks and, if you can, the **Update now** button](../getting-started/updating.md), and apply releases promptly. Security fixes ship as ordinary releases. CI audits Horde's dependencies and image daily; that only helps if you update.

## Sign-in must stay on {#no-auth}

`HORDE_AUTH_DISABLED=1` makes every request an administrator. It exists for a proxy that authenticates users itself. Never combine it with a public port, and do not rely on it without a proxy that you have tested cannot be bypassed.

## Do not allow private URLs {#private-urls}

`HORDE_ALLOW_PRIVATE_URLS=1` lets downloads and previews reach addresses on your own network. A signed-in user could then make the server fetch internal services. Leave it off.

## The Security card {#checklist-card}

**Settings → System → Security** (administrators) lists, computed by the server from what it can see: whether *this* page came over HTTPS, whether a proxy is forwarding without `HORDE_TRUST_PROXY`, from an address that `HORDE_TRUSTED_PROXIES` leaves out, or without `X-Forwarded-For` or `X-Forwarded-Proto` (it names the missing one), whether `HORDE_ALLOWED_HOSTS` is `*`, whether two-factor authentication is required, which administrators lack it and (when it is required of everyone) which other accounts have not enrolled yet, `HORDE_AUTH_DISABLED`, `HORDE_ALLOW_PRIVATE_URLS` and whether an update is waiting. A tick means fine, a `!` means look at it. It is guidance, not a scanner: it cannot see your firewall, your certificate or your password strength, nor a proxy that sends no forwarded headers at all while the page is open over plain HTTP.

## Hearing about attacks {#alerts}

Add a [notification](notifications.md) target. **Failed sign-ins** (on for new targets) tells you when ten wrong passwords or codes hit one account within an hour, at the sign-in page or later when someone with a stolen session guesses the password in *Account settings* ("12 failed sign-ins in the last hour from 5 addresses"), at most once an hour per account. **Sign-in from a new device** (off by default) tells you every time an account signs in from a browser it has no session on. The sign-in throttle itself is described in [Passwords and sessions](authentication.md#passwords-and-sessions): back-off per address, a per-name slowdown, and after 50 failures against one name in a day, one attempt per ten seconds from anywhere.

## Remaining risks {#risks}

Be honest with yourself about what this does **not** fix:

- **A signed-in user can make the server fetch URLs.** Downloads, previews and playlist imports go through yt-dlp. Horde checks the address that was typed before the call, but yt-dlp then resolves names and follows redirects itself, so a public address that redirects to an internal one is still fetched ([details](security.md#private-urls)). That includes stream previews, which any signed-in member can use, and it is a known limitation. Do not create accounts for people you would not trust with a shell-like tool on that host.
- **Members are trusted not to be hostile.** They share the library and can see every video; a member with the `download` permission uses your bandwidth and disk, one with `use_ai` can spend your AI provider budget.
- **Cast links are bearer URLs.** A signed `?mt=` media link works without a login for 12 hours for one video; anyone who gets the URL can fetch that video.
- **The wiki is public.** `/wiki` and the interface files carry no data but are served without signing in.
- **The secrets live in `DATA_DIR`.** Session hashes, the signing key (`secret_key`) and each account's two-factor secret are in the data folder and its backups. Protect them like the library itself.
- **A stolen session is a signed-in user.** Two-factor authentication protects the sign-in, not a cookie already issued. Horde asks an administrator for the password (and a code) again, within the last 10 minutes, before the actions that would let a thief keep the account: adding a user, making someone an administrator or taking that away, disabling an account, changing permissions, setting another account's password, signing another account out, resetting or deleting an account, a factory reset, and changing the two-factor requirement. Setting your own password needs the current one. A thief with a cookie that is under ten minutes old, or one holding the administrator's password, is not stopped by this. Use *Signed-in devices* to end sessions; changing the password ends them all.
- **A big flood can still keep a new browser out.** Hashing is capped to protect the server, and a flood from many addresses (a /64 each is enough) can fill what is left of it. One slot is reserved for a browser that holds the `horde_device` cookie, and made-up names can use only about half, so the owner on their usual browser is still judged. A browser without the cookie (a new device, cleared cookies) can be answered `503` `busy` for as long as the flood runs. While it is busy a real name and a made-up one can answer differently, which tells an attacker who is flooding which names exist. The mitigation is a rate limit at the reverse proxy on the sign-in routes ([above](#rate-limit)); `python -m app.cli reset-password` and a session that is already signed in are unaffected.
- **Demoting, disabling and factory reset are behind the password check, not out of reach.** Demoting or disabling another administrator, changing permissions, signing another account out and a factory reset (even erasing the media) ask for the password again, but a cookie stolen within ten minutes of the owner's last password check can still do them. End sessions in *Signed-in devices* quickly if you suspect a theft, and keep backups.
- **Sign-in is a single-process, in-memory throttle.** A restart forgets the counters.
- **Guessing codes slowly over weeks.** A six-digit code has a million values. Wrong codes against one account make that account's code step wait twice as long after every ten of them (from 30 seconds up to an hour, forgotten after a day without failures), and a right password does not reset that. A patient attacker holding the password can still make about 1.7 thousand guesses a week; since the app accepts the code for its own 30 seconds and the ones either side, three codes are valid at any moment, so that is roughly a 1 in 4 chance of getting in per year. The failed-sign-in alerts will tell you long before, which is why the password must stay secret and why you should read them. While such an attack runs, the account's real owner also waits at the code step; `python -m app.cli reset-password` and `reset-2fa` always work.
- **Hammering a name slows its owner, unless the browser is known.** After many failures against one name from anywhere, that name accepts one attempt every ten seconds. A browser that has signed in as the account before carries a signed `horde_device` cookie and is exempt from that name-wide slowdown (it keeps its own per-device and per-address limit), but a new browser or a cleared cookie waits. The cookie is retired when the password changes.
- **No email.** Password recovery needs the server log or the CLI, by design.

## Related

- [Remote access](remote-access.md)
- [Security](security.md)
- [Accounts and sign-in](authentication.md)
- [Security model](../design/security-model.md)
- [Ports & networking](ports-networking.md)
