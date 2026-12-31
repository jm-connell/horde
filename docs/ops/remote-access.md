# Remote access

Horde is for a LAN by default. Its own [sign-in](authentication.md) has throttled passwords and optional [two-factor authentication](authentication.md#two-step-sign-in), but no email recovery, and an administrator can use any configured OpenRouter key. Do not publish host port **8686** raw: to reach Horde from outside either use a VPN (below) or follow the [internet exposure checklist](internet-exposure.md).

See [Security model](../design/security-model.md) and [Ports & networking](ports-networking.md).

```text
Preferred:  Client ──► Tailscale/VPN ──► Horde on LAN :8686

Optional:   Internet ──► Caddy/nginx (TLS) ──► 127.0.0.1:8686   (follow the checklist)
```

## Preferred: Tailscale / WireGuard {#tailscale}

Reach Horde as if you were on the LAN. No public port, no reverse proxy required.

1. Install [Tailscale](https://tailscale.com/) (or WireGuard) on the Docker / TrueNAS host that runs Horde, **or** use an existing subnet router that can reach that host.
2. Leave Compose publishing `8686:8080` on the LAN (or bind to a LAN IP only — see [Compose bind tip](#compose-bind-tip) below).
3. From a device on the same Tailnet, open `http://<tailscale-hostname-or-ip>:8686` (or your MagicDNS name).

!!! tip "Want offline videos and the installable app?"
    Those need an **https://** address. Tailscale can provide one for free on
    your private tailnet with `tailscale serve`. See
    [Offline & installed app → Setting up HTTPS](../guides/offline.md#https), and
    [this](../guides/offline.md#slow-starts) if videos start slowly away from home.

Chromecast and similar receivers usually live on the home LAN, not on Tailscale. Prefer casting while you are on the same LAN as Horde; remote VPN access is for the browser UI and downloads admin.

WireGuard works the same way: join the LAN (or route to it), then use the Horde LAN URL. Horde does not need WireGuard-specific config.

## Public HTTPS {#public}

To publish Horde under a public name with its own login, TLS, `HORDE_TRUST_PROXY`, `HORDE_ALLOWED_HOSTS` and required two-factor authentication, follow the [internet exposure checklist](internet-exposure.md). It has Caddy and nginx examples and the risks that remain.

## Public HTTPS with an extra gate: Caddy + HTTP Basic Auth {#caddy-basic-auth}

An optional second gate in front of Horde's own login, handled by **Caddy** and not by Horde.

1. Bind Horde so the internet cannot hit it directly — e.g. publish `127.0.0.1:8686:8080` (see below) and put Caddy on the same host.
2. Generate a bcrypt hash for Basic Auth (`caddy hash-password`).
3. Example Caddyfile:

```caddyfile
horde.example.com {
        basicauth {
                # username + bcrypt hash from: caddy hash-password
                admin $2a$14$REPLACE_WITH_YOUR_HASH
        }
        reverse_proxy 127.0.0.1:8686
}
```

4. Point DNS for `horde.example.com` at the host; Caddy obtains TLS automatically when ports 80/443 are reachable.

!!! warning "Casting through Basic Auth"
    Chromecast (and similar) often cannot send HTTP Basic credentials when fetching media. Prefer [Tailscale / VPN](#tailscale) for day-to-day use, and keep casting on the LAN. Cross-origin media access assumes a trusted path (see [Security](security.md)). Behind a reverse proxy on a public name, also set `HORDE_ALLOWED_HOSTS`.

If Caddy runs in Docker on the same Compose network, `reverse_proxy horde:8080` instead of `127.0.0.1:8686`.

## Under a path of a shared address {#base-path}

A proxy can tell apps apart by name (`horde.example.com`, `photos.example.com`) or by path (`example.com/horde`, `example.com/photos`). **A name of its own is the better choice for Horde**: it needs nothing here, and keeps Horde apart from the other apps in the browser ([what sharing means](#base-path-limits)). When you have one name only, give Horde a path:

**Does this name open Horde now, without a path?** Then follow [Moving](#base-path-move) instead: in the wrong order, browsers that know Horde there are locked out of everything at the name.

1. With Horde 1.6.1 or newer, set `HORDE_BASE_PATH` to the path in `.env` and recreate the container (`docker compose up -d`). In Portainer, add it under the stack's **Environment variables**, save, and choose **Pull and redeploy** with **Re-pull image** ticked. Only the path, not the whole address, and capitals count. The log then says `Serving Horde at the path /horde`, or why it ignored the setting:

    ```bash
    HORDE_BASE_PATH=/horde
    ```

2. Send that path to Horde, as it is. No rewriting of pages is needed; remove any (`sub_filter` and the like) you had.

    === "nginx"

        ```nginx
        # In the server block of the shared name.
        location /horde/ {
            # No slash or path after the port: Horde gets /horde/... as it came.
            proxy_pass http://127.0.0.1:8686;
            proxy_set_header Host              $http_host;
            proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_http_version 1.1;
            proxy_buffering off;       # progress and Ask answers arrive as they come
            proxy_read_timeout 1h;
            client_max_body_size 0;    # uploads and imports can be large
        }
        ```

    === "Caddy"

        ```caddyfile
        example.com {
                redir /horde /horde/
                handle /horde/* {
                        reverse_proxy 127.0.0.1:8686
                }
        }
        ```

    === "Traefik (labels)"

        ```yaml
        labels:
          - traefik.enable=true
          - traefik.http.routers.horde.rule=Host(`example.com`) && PathPrefix(`/horde`)
          - traefik.http.services.horde.loadbalancer.server.port=8080
        ```

    **Is nginx or Caddy in a container itself?** There, `127.0.0.1` is that container, and the browser shows a 502 error. Use `http://horde:8080` when it shares a Docker network with Horde, and otherwise the server's own address, such as `http://192.168.1.10:8686`.

3. Open `https://example.com/horde/`. As behind any proxy, set `HORDE_TRUST_PROXY=1` when the proxy is the only way in, `HORDE_ALLOWED_HOSTS` when the name is not a local one, and `HORDE_PUBLIC_URL` for links in notifications (with or without the path). For a public name follow the [checklist](internet-exposure.md) too, and put `/horde` in front of the paths in its [rate limit](internet-exposure.md#rate-limit) example.

**A white page, or a line saying that Horde is still loading?** The path in `HORDE_BASE_PATH` and the one in the proxy are not the same (capitals count), only one of the two is set, or Horde ignored the setting (the log says why).

A proxy that takes the path off on the way (`proxy_pass http://127.0.0.1:8686/;` with a slash, Caddy's `handle_path`, Traefik's `StripPrefix`) works as well: Horde answers with and without it. Its own port goes on working too, and leads to the same path: `http://192.168.1.10:8686` opens `http://192.168.1.10:8686/horde/`. Health checks and monitoring can keep using `/api/ping` and `/api/metrics` there. A script that signs in with a user name has to use the path (`/horde/api/…`) throughout, since the session cookie applies there only.

### Moving a Horde that people use already {#base-path-move}

On its **own port** nothing needs doing: browsers and phones that open the old address are led to the new one, at the latest the second time.

When Horde had the **whole name before** (`https://example.com/`) and now gets a path of it, do it in this order, and nobody notices:

1. Update Horde (1.6.1 or newer), set `HORDE_BASE_PATH`, recreate the container, and check that the log says `Serving Horde at the path /horde`. **Leave the proxy alone**: it still sends the whole name to Horde, and `https://example.com/` now leads to `https://example.com/horde/`.
2. Let everybody open Horde once at the old address, on each phone and computer that used it, until the address shows `/horde/` (a few seconds).
3. Now change the proxy: `/horde/` for Horde, the rest for whatever else you have.

**Why the order matters.** Browsers keep a helper of Horde's for the name (the service worker behind offline videos). One that was not open in step 2 goes on showing Horde's page for the whole name, the other apps' addresses too, and says **"Can't reach Horde"**. If it used 1.6.1 or newer there before, it finds out by itself. If not, or if you changed the proxy already: **do not clear anything in the browser** (that deletes the videos saved offline). Send this one file to Horde for a few weeks, and the browser heals within seconds of opening the page:

=== "nginx"

    ```nginx
    location = /sw.js { proxy_pass http://127.0.0.1:8686; }
    ```

=== "Caddy"

    ```caddyfile
    handle /sw.js {
            reverse_proxy 127.0.0.1:8686
    }
    ```

If another app at the root has a `/sw.js` of its own, that one takes the old helper's place instead, once the browser has been closed and opened again.

What else changes for people at the same name: they stay signed in, and their offline videos are listed at the new path. Bookmarks, the app on the home screen, the "send links" bookmark or iPhone Shortcut and invite links that were sent already have the old address: make them again. If the name was served over HTTPS, browsers go on insisting on HTTPS for it, on every port, for up to a year: Horde told them to when it had the name to itself.

**Taking the path away again**: everybody signs in once more, and sees their offline videos again after that. Old `/horde/…` bookmarks open a page that says so, with a link to the library.

### What to know {#base-path-limits}

- **Apps on one name are not separated in the browser.** For the browser they are one site, so a script in another app under `example.com` can use Horde as you while you are signed in, and reads what Horde keeps in the browser. Only share the name with apps you trust as much as Horde. The session cookie is limited to the path, so the other apps' servers do not receive it (a browser that was signed in before a move has its cookie changed when it opens Horde there).
- **One Horde per name.** Two of them (`/horde` and `/horde2`) would mix up their settings and offline videos in the browser.
- **Another name or port starts afresh in the browser**: sign in there, install the app on your phone and save offline videos again. The old ones stay under the old address until you remove them there. (The same name with a path: [see above](#base-path-move).)
- **Custom CSS** that uses one of Horde's own files needs the path in it: `url(/horde/api/backgrounds/…)`. The editor says so, and warns when an address leaves it out.
- **HTTPS only for the name is up to the proxy.** Horde sends no `Strict-Transport-Security` under a path, since that would also apply to other apps at the same name, on every port.
- The path is read when Horde starts, and is the same for everybody.

## SSO (Authelia, Authentik, Cloudflare Access)

Put your existing SSO / identity gateway in front of Horde the same way as Caddy: terminate TLS and auth on the gateway, then reverse-proxy to Horde on localhost or the Docker network.

Horde does not ship Authelia or Authentik configs. Follow their docs for a forward-auth or proxy-auth setup, then point the upstream at Horde. Examples of gateways people use: [Authelia](https://www.authelia.com/), [Authentik](https://goauthentik.io/), [Cloudflare Access](https://www.cloudflare.com/zero-trust/products/access/).

## Compose bind tip

Default Compose publishes on all interfaces:

```yaml
ports:
  - "8686:8080"
```

To accept connections only from the host (so a local reverse proxy is the only ingress):

```yaml
ports:
  - "127.0.0.1:8686:8080"
```

To bind a LAN interface only, use that host IP instead of `127.0.0.1`. See [Ports & networking](ports-networking.md) and [Environment variables](environment.md).

## Do not expose these

| Service | Why |
|---------|-----|
| **Ollama** (`11434`) | Unauthenticated model API; keep on LAN / Docker network only |
| **bgutil-pot** | Internal POT helper for yt-dlp; no public role |
| **AI provider API key** | Lives in Horde settings / env — anyone who reaches Horde can use or change it |

Horde’s default threat model is “trusted network or trusted gateway.” To go beyond that, follow the [internet exposure checklist](internet-exposure.md).

## Related

- [Internet exposure checklist](internet-exposure.md)
- [Security model](../design/security-model.md)
- [Accounts and sign-in](authentication.md) (including `HORDE_AUTH_DISABLED` for an authenticating proxy)
- [Ports & networking](ports-networking.md)
- [Updating](../getting-started/updating.md)
- [Troubleshooting](troubleshooting.md)
- [FAQ](../reference/faq.md)
