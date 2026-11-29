# Horde

[![Latest release](https://img.shields.io/github/v/release/jm-connell/horde?label=release)](https://github.com/jm-connell/horde/releases/latest)
[![CI](https://github.com/jm-connell/horde/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jm-connell/horde/actions/workflows/ci.yml)
[![Docker image](https://img.shields.io/badge/image-ghcr.io-2496ED?logo=docker&logoColor=white)](https://github.com/jm-connell/horde/pkgs/container/horde)
[![Docs](https://img.shields.io/badge/docs-jm--connell.github.io%2Fhorde-0aa4c8)](https://jm-connell.github.io/horde/)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/jm-connell)

Horde is a self-hosted media archive, downloader and player. It builds on
yt-dlp, SponsorBlock, FFmpeg and other great projects ([Built with](#built-with))
to give you a full-featured, private video platform on your own hardware.
Horde started as an archive, and now also supports streaming from YouTube
without downloading, live streams included.

You can customize Horde heavily without knowing how to code: nearly everything
is adjustable in Settings, and for anything else you describe the look you
want to **Ask**, the built-in assistant, and it writes the custom CSS for you
and previews it before you keep it.

![Home with Continue watching above the Recommended feed and its categories](docs/assets/screenshots/recommended.webp)

**[▶ Watch the one-minute tour](https://jm-connell.github.io/horde/#tour)**

It's built for a household, not just one person: one administrator plus member
accounts, each with their own watch history, recommendations, AI chats and
appearance. The admin decides what each member may do, such as download,
delete or use AI.

One of Horde's core (but optional) features is AI, either a local model on
your own hardware or a cloud provider such as OpenRouter. It powers video
summaries and chat, smart search across your whole library and the channels you
subscribe to, a transparent and tunable recommendation feed, and more.

## Why Horde

I've used Plex for years and still use it almost every day. It's great for
movies and TV, but it falls short on "Other" videos: the organization isn't
great, and an archive of YouTube-style videos is hard to navigate. Horde gives
you an interface closer to YouTube (better, in my biased opinion), so your
archive is easy to get around, whether you import an existing library or
download into Horde from the web UI with yt-dlp.

I've spent a huge amount of time on Horde since I started it in June 2026, and
I'm very happy with where it is. I want it to be useful to as many people as
possible, so please send feedback: bugs, missing features, or anything else it
needs. Horde is still under active development and my first priority is making it polished and accessible, so feedback is appreciated.

Horde is free and open source. If you enjoy it and want to support its
development, please consider [sponsoring me on GitHub](https://github.com/sponsors/jm-connell).

---

Horde is a single Docker container: a FastAPI backend that serves the React UI,
the API and an offline copy of the documentation. Docker Compose also starts a
small [bgutil POT](https://github.com/Brainicism/bgutil-ytdlp-pot-provider)
container that helps YouTube downloads work without a Google login. A bundled
Ollama container for local AI is optional. Horde is built for TrueNAS with
Dockge and runs on any Linux Docker host.

Documentation: [jm-connell.github.io/horde](https://jm-connell.github.io/horde/),
or **Settings → System → Documentation** (`/wiki/`) in a running Horde.
Interactive API reference: `/docs`.

## Features

- **Downloads**: paste any yt-dlp-supported URL, pick a quality preset, and
  follow a queue with live progress, pause and resume. Imports whole YouTube
  playlists.
- **Library**: channel sidebar, hybrid search, tags, bulk selection, continue
  watching, and YouTube channel video lists to browse, preview and download
  uploads you don't have yet.
- **Ask**: one chat, opened from the top bar on every page, that answers about Horde
  itself (how-to, finding and changing settings, your own library, custom
  CSS), about the video you are watching, or about what YouTube channels said
  in their videos. Channels are indexed from their captions, with no
  download; the search bar finds every moment that mentions your words, and
  a question such as "What does The Car Care Nut say about the 2004 4Runner?"
  gets an answer that cites each point with a link to the moment it was said
  and compares channels that disagree. Searching works without AI; asking
  needs a chat model.
- **Make it yours, no coding needed**: thirteen themes, your own colours,
  fonts and background effects, and a setting for nearly everything. Ask
  writes custom CSS from a description ("rounder video cards", "hide the
  channel sidebar") for whatever the settings do not cover.
- **Files on disk**: saved as `Channel/Year/Title [id].ext`, so browsing the
  share over SMB matches the UI.
- **Import**: upload in the browser, or copy `.mp4` / `.mkv` / `.webm` / `.m4v` / `.mov` files
  into the media folder. New files wait in a review queue before joining the
  library.
- **Recommended**: a home feed for when you don't know what to watch: new
  uploads from your channels, more like what you've been watching, channels
  you've never seen (found on YouTube in the background, gently rate limited)
  and the odd throwback, with "not interested" and channel suggestions.
- **Comments**: the top YouTube comments of every video, with the most
  popular discussions' replies, are saved with it, show under the video,
  count in search and tell Ask what viewers thought. More load from YouTube
  on request.
- **Live chat replay**: a past livestream replays its chat beside the video,
  in step with playback, read from YouTube while you watch (never saved).
- **Player**: standard, theater and windowed modes, mini player,
  picture-in-picture, Chromecast, AirPlay, SponsorBlock, chapters and
  subtitles. Videos play as stored, without live transcoding; devices that
  cannot play AV1 can get an H.264 copy made ahead of time (Playback
  compatibility, Settings → Library).
- **YouTube streaming**: preview a video before deciding to download it. Works
  for most videos, but quality varies and it can break when YouTube changes.
- **Live streams**: subscribe to channels, see which are live in the sidebar, and
  watch with rewind back to the start of the broadcast (up to 24 hours), up to 4K
  when the broadcast offers it.
- **Playlists**: your own lists, imported YouTube playlists, or subscribed
  playlists that pick up new videos as they are added.
- **YouTube history**: import your watch history, subscriptions and playlists
  from Google Takeout to mark what you have seen and shape recommendations.
- **Installed app and offline**: install Horde to a phone's home screen and
  save videos to the device to watch without a connection (needs HTTPS).
- **Accounts**: one administrator plus members, each with their own watch
  history, AI chats and appearance; members get only the permissions the admin
  grants. Optional two-step sign-in.
- **AI** (optional): summaries, chapters, tags, semantic search, related
  videos and sharper recommendations, with any OpenAI-compatible provider
  (OpenRouter, OpenAI, Gemini, Groq, Ollama, LM Studio, …).

Horde is meant for a home network or VPN. Everyone signs in, but before
exposing it to the internet, follow the
[internet exposure checklist](https://jm-connell.github.io/horde/ops/internet-exposure/).
See [Accounts and sign-in](https://jm-connell.github.io/horde/ops/authentication/),
including how to reset a lost admin password.

## Screenshots

![Watch page with the Horde player, AI summary, and related videos](docs/assets/screenshots/player.webp)

[![Ask answering what a channel said, with numbered references to the videos and timestamps](docs/assets/screenshots/ask.webp)](https://jm-connell.github.io/horde/#tour)

![Channel page listing downloaded videos next to uploads that are not downloaded yet](docs/assets/screenshots/channel-feed.webp)

![Subscriptions page listing followed channels](docs/assets/screenshots/subscriptions.webp)

![Download page with URL field, quality, and destination](docs/assets/screenshots/downloads.webp)

## Quick start

**On your own computer:** the [desktop app](https://jm-connell.github.io/horde/getting-started/install-desktop/)
(beta) installs from one file on Windows, macOS (Apple silicon) and Linux,
with no Docker. It is new and not signed yet, so the page shows the clicks to
get past the first-open warning. The rest of this section is the Docker install, the
better choice for a home server or NAS.

Full walkthroughs: [Install with Docker](https://jm-connell.github.io/horde/getting-started/install-docker/)
and [TrueNAS / Dockge](https://jm-connell.github.io/horde/getting-started/truenas-dockge/).

### Requirements

- 64-bit Linux host (x86 or ARM, including a Raspberry Pi 4/5) with Docker, the
  Docker Compose plugin (`docker compose version` reports v2 or newer) and Git.
  Windows (WSL 2), macOS, Unraid, Synology, Portainer and Proxmox:
  [Other platforms](https://jm-connell.github.io/horde/getting-started/other-platforms/).
- Run all commands in a shell on the host (SSH or the TrueNAS shell), not in
  Dockge's per-container **Bash** button.
- If Docker reports `permission denied`, prefix `docker` commands with `sudo`.

### 1. Clone

Compose downloads the published image (`ghcr.io/jm-connell/horde`, x86 and
ARM); the checkout holds the compose file, `.env.example` and `update.sh`. Use
`git clone`, not a ZIP, so `update.sh` can update it later. The third line
moves the checkout to the newest release, so it matches the image (`main` can
be ahead of it):

```bash
git clone https://github.com/jm-connell/horde.git
cd horde
git checkout -B horde-release "$(git describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-*')"
```

TrueNAS / Dockge: clone into the Dockge stacks folder so the folder name is the
stack name. Do not use **Add Stack** with only `docker-compose.yml`; the stack
needs the whole checkout (`.env.example`, `update.sh`).

```bash
cd /mnt/tank/dockge/stacks          # your DOCKGE_STACKS_DIR
git clone https://github.com/jm-connell/horde.git horde
cd horde
git checkout -B horde-release "$(git describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-*')"
```

### 2. Create folders

Create a media folder and a data folder outside the repo, owned by the user
Horde should write files as (`id -u` / `id -g`):

```bash
mkdir -p /home/you/horde-media /home/you/horde-data
sudo chown -R "$(id -u):$(id -g)" /home/you/horde-media /home/you/horde-data
```

### 3. Configure

```bash
cp .env.example .env
```

Set these in `.env`:

| Variable | Value |
|----------|-------|
| `PUID` / `PGID` | Output of `id -u` / `id -g` (TrueNAS: Credentials → Local Users). Not `0`. |
| `DOWNLOADS_PATH` | Full path of the media folder. May be a network share. |
| `DATA_PATH` | Full path of the data folder (database, thumbnails). Must be a local disk, not SMB/NFS: SQLite can corrupt on network filesystems. Use a folder only Horde uses, never a parent folder or the media folder: Horde takes ownership of what is inside it at start. |

Both paths start out empty and Horde will not start until they are set. Point
them at the folders from step 2: Docker creates a missing path owned by root,
and Horde cannot save downloads there. Keep paths in
`.env`, not in `docker-compose.yml`. Horde runs the published image; nothing is
built on your machine.

### 4. Start

```bash
docker compose up -d
```

Dockge: menu → **Scan Stacks Folder**, open `horde`, **Deploy**. Do not edit
the volume lines in the compose editor. The first start downloads about 400 MB.

### 5. Open

Go to `http://<server-ip>:8686` (host port 8686, not 8080), create the admin
account and complete the setup wizard. To verify: `docker compose ps` shows
`horde` as `Up (healthy)`, and `curl -s http://127.0.0.1:8686/api/health`
returns `"status":"ok"`. Common errors:
[troubleshooting table](https://jm-connell.github.io/horde/getting-started/install-docker/#if-something-goes-wrong).

### Optional

- **Imports:** `.mp4` / `.mkv` / `.webm` / `.m4v` / `.mov` files copied into the media folder
  (for example over SMB) appear in **Import** within `SCAN_INTERVAL_SEC`
  (default 60s).
- **AI:** choose a provider in the setup wizard or Settings → AI (any
  OpenAI-compatible URL, plus an API key if required). For local models without
  your own server, run `docker compose --profile ai up -d` and choose "Run
  Ollama for me". Docker networking: [AI setup](docs/ops/ai-setup.md).
- **GPU or a different port:** put these in `docker-compose.override.yml` next
  to `docker-compose.yml`. Compose reads it automatically and updates do not
  touch it. See [GPU](https://jm-connell.github.io/horde/ops/environment/#gpu)
  and [Change the port](https://jm-connell.github.io/horde/ops/ports-networking/#change-the-port).

## Update

The **Update now** button in **Settings → System → Updates** updates Horde from
the browser. It needs a one-time setup: a cron job on the host that runs
`scripts/update_watch.sh` every minute as root (TrueNAS: System → Advanced
Settings → Cron Jobs). Horde itself never gets access to Docker; the button
leaves a request that the cron job picks up. Steps:
[Updating](https://jm-connell.github.io/horde/getting-started/updating/#update-from-the-app).

From a shell on the host, the same update is:

```bash
cd /path/to/horde          # e.g. /mnt/tank/dockge/stacks/horde
bash update.sh
```

Either way, `update.sh`:

- backs up the database,
- moves to the newest release (set `HORDE_UPDATE_CHANNEL=main` in `.env` to
  follow every commit instead; that needs a build from source),
- pulls the new image (or rebuilds it, when building from source), recreates
  the containers and waits until Horde reports healthy,
- rolls back automatically if the new version does not start.

`bash update.sh --rollback` undoes the last update. Videos and settings are not
affected. If the update ran a database migration, `--rollback` refuses unless you
add `--restore-db`, which restores the pre-update database backup. After an update, hard-refresh the browser (`Ctrl+Shift+R`). On
Dockge, reload the page instead of clicking **Deploy**: the script has already
recreated the stack.

Do not run `git reset --hard` or edit `docker-compose.yml` to get past a failed
update; see [Updating](https://jm-connell.github.io/horde/getting-started/updating/)
for what to do instead. Updates only ever install releases, using the
published image; to build on the host instead, see
[Build from source](https://jm-connell.github.io/horde/getting-started/updating/#build-from-source).

yt-dlp is pinned in the image and updates with Horde. To install the newest
yt-dlp on every container start instead, set `YTDLP_AUTO_UPDATE=1` in `.env`.

## Configuration

Settings that live in `.env` (most others are in the app's Settings page):

| Variable | Purpose |
|----------|---------|
| `PUID` / `PGID` | User and group Horde writes files as (default `1000`) |
| `DOWNLOADS_PATH` | Host folder for videos, mounted at `/downloads` |
| `DATA_PATH` | Host folder for the database and thumbnails, mounted at `/app/data` (local disk only) |
| `HORDE_IMAGE` | Image to run (default: the published `ghcr.io/jm-connell/horde:latest`; set only for a fork's image) |
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.build.yml` builds the image from the checkout instead of pulling it |
| `SCAN_INTERVAL_SEC` | How often the media folder is rescanned for new files (default `60` seconds) |
| `HORDE_LIVE_POLL_SEC` | Seconds between live checks of a subscribed channel (default `300`, `0` = off) |
| `YTDLP_COOKIE_FILE` | Optional cookies file for age-restricted or members-only videos. In Docker, use a path inside the container: put the file in your `DATA_PATH` folder and set `/app/data/cookies.txt` |
| `OPENROUTER_API_KEY` | Optional; overrides the key saved in Settings → AI while the provider is OpenRouter |
| `HORDE_UPDATE_CHANNEL` | Used by `update.sh`: `release` (default), `prerelease` or `main` |
| `HORDE_ALLOWED_HOSTS` | Extra host names to accept, e.g. a domain name behind a reverse proxy |
| `HORDE_TRUST_PROXY` | `1` behind a reverse proxy you control |
| `HORDE_AUTH_DISABLED` | `1` only when a reverse proxy handles sign-in and is the only way in |

After editing `.env`, apply it with `docker compose up -d`. Every variable:
[Environment variables](https://jm-connell.github.io/horde/ops/environment/).

## YouTube access

The `bgutil-pot` container generates YouTube's proof-of-origin tokens, so no
Google login is needed. Keep download concurrency low
(`MAX_DOWNLOAD_CONCURRENCY`, default `2`) to avoid being flagged.

If downloads fail with bot or sign-in errors, check Settings → System for the
token service status and the last error. As a fallback, save a cookies file as
`cookies.txt` inside your `DATA_PATH` folder and set
`YTDLP_COOKIE_FILE=/app/data/cookies.txt` in `.env`, then run
`docker compose up -d`. Horde only attaches cookies to a video after YouTube has
blocked it as age-restricted or members-only. Details:
[YouTube access](https://jm-connell.github.io/horde/ops/youtube-access/).

## Notes

- **Playback compatibility** (Settings → Library): AV1 only (default), H.264
  up to 1080p, H.264 at full resolution (converts 1440p/4K downloads, replacing
  the originals), or AV1 plus an H.264 copy (up to 1080p by default). The
  player picks the file the device can play. H.264 encoding uses a GPU when one
  is passed to the container, otherwise the CPU.
- **Channel video lists** are YouTube-only. Other yt-dlp sites still download.
- **Health endpoints**: `GET /api/health` (status; version and details when
  signed in), `GET /api/ready` (database, migrations and workers; `503` when not
  ready), `GET /api/ping` (liveness).

## Documentation

| Topic | Wiki section |
|-------|--------------|
| Install, TrueNAS, first run, updating | [Getting started](https://jm-connell.github.io/horde/getting-started/install-docker/) |
| Library, player, downloads, AI | Using Horde |
| Every setting | Settings |
| Environment variables, storage, troubleshooting | Configuration & ops |
| Architecture and design decisions | Architecture, Design decisions, Decision records |
| API reference | `/docs` on a running Horde |

The same documentation is at [jm-connell.github.io/horde](https://jm-connell.github.io/horde/)
and at `/wiki/` in every Horde. Its source is in [`docs/`](docs/).

## Local development

```bash
./start.sh          # Linux: backend on :8080, Vite dev server on :5173
# Windows: dev.bat
```

Open `http://localhost:5173`. Set `SKIP_WIKI=1` to skip building the wiki.
Run tests with `pytest` in `backend/` and `npm test` in `frontend/`; CI runs
the full set on every pull request and push to `main`. See
[Local development](https://jm-connell.github.io/horde/getting-started/local-dev/)
and [Automated testing](https://jm-connell.github.io/horde/getting-started/testing/).
Contributor guidelines: [`CONTRIBUTING.md`](CONTRIBUTING.md) and
[`CLAUDE.md`](CLAUDE.md).

## Built with

Horde stands on a lot of other people's work:

- [yt-dlp](https://github.com/yt-dlp/yt-dlp) for every download, stream
  preview, channel video list and comment fetch
- [FFmpeg](https://ffmpeg.org/), using
  [Jellyfin's build](https://github.com/jellyfin/jellyfin-ffmpeg) for hardware
  encoding
- [bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider),
  which keeps YouTube working without a Google login
- [SponsorBlock](https://sponsor.ajay.app/) and
  [Return YouTube Dislike](https://returnyoutubedislike.com/), community
  services Horde reads from
- [Shaka Player](https://github.com/shaka-project/shaka-player) for streaming
  and live playback
- [FastAPI](https://fastapi.tiangolo.com/), [SQLModel](https://sqlmodel.tiangolo.com/),
  [Alembic](https://alembic.sqlalchemy.org/) and [SQLite](https://sqlite.org/)
  (FTS5 powers search) on the backend
- [React](https://react.dev/), [Vite](https://vite.dev/),
  [Tailwind CSS](https://tailwindcss.com/) and
  [TanStack Query](https://tanstack.com/query) on the frontend
- [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/) for the
  documentation
- [Ollama](https://ollama.com/) and [OpenRouter](https://openrouter.ai/) as the
  usual AI providers

## License

Horde is free software, released under the
[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only). You may run,
study, change and share it for any purpose, commercial use included. If you
distribute Horde, or let other people use a modified version over a network,
you must make the source of your version available to them under the same
licence; the **Source on GitHub** link in the app's footer does that for an
unmodified Horde.

Copyright (C) 2026 jm-connell

This program is distributed in the hope that it will be useful, but WITHOUT
ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more
details. Full terms: [`LICENSE`](LICENSE). The licences of the third-party software Horde ships are listed in [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).
