<p align="center">
  <img src="frontend/public/horde-icon.webp" width="112" alt="">
</p>

<h1 align="center"><img src="docs/assets/wordmark.svg" height="40" alt="Horde"></h1>

<p align="center">
  Your own private video platform: archive, download, stream and watch.
</p>

<p align="center">
  <a href="https://jm-connell.github.io/horde/#tour"><b>Tour</b></a> ·
  <a href="#quick-start"><b>Install</b></a> ·
  <a href="https://jm-connell.github.io/horde/features/"><b>Features</b></a> ·
  <a href="https://jm-connell.github.io/horde/"><b>Docs</b></a> ·
  <a href="https://github.com/sponsors/jm-connell"><b>Sponsor</b></a>
</p>

<p align="center">
  <a href="https://github.com/jm-connell/horde/releases/latest"><img src="https://img.shields.io/github/v/release/jm-connell/horde?label=release&labelColor=161b22&color=0e7490" alt="Latest release"></a>
  <a href="https://github.com/jm-connell/horde/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/jm-connell/horde/ci.yml?branch=main&label=tests&labelColor=161b22" alt="Tests"></a>
  <a href="https://github.com/jm-connell/horde/pkgs/container/horde"><img src="https://img.shields.io/badge/docker-ghcr.io-0e7490?labelColor=161b22" alt="Docker image"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-0e7490?labelColor=161b22" alt="License: AGPL-3.0"></a>
</p>

Horde is a self-hosted media archive, downloader and player. It builds on
yt-dlp, SponsorBlock, FFmpeg and other great projects ([Built with](#built-with))
to give you a full-featured, private video platform on your own hardware.
Horde started as an archive, and now also supports streaming from YouTube
without downloading, live streams included.

Save videos, playlists and whole channels, or just stream them, and watch it all
in one place: a library with search, playlists and watch history, a player with
SponsorBlock and chapters, and a home feed of things you'll want to watch next.
Subscribe to a channel and its new uploads can download themselves. What you save
stays on your own disks as ordinary video files.

The interface is yours to shape, with thirteen themes, your own colours and fonts,
and a setting for nearly everything. Horde works on your computer and your phone,
and supports multiple users, each with their own history and recommendations.

![Home with Continue watching above the Recommended feed and its categories](docs/assets/screenshots/recommended.webp)

**[▶ Watch the one-minute tour](https://jm-connell.github.io/horde/#tour)**

Optional AI features add video summaries, smarter search and **Ask**, a built-in
assistant that answers questions about your videos and channels and can change
settings or restyle Horde for you. Use a local model or any OpenAI-compatible
provider.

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

## Features

- **Archive and download**: paste a link to a video, playlist or channel from
  YouTube or [other sites yt-dlp supports](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md),
  or subscribe and let new uploads download themselves. You can also import video
  files you already have. Everything is saved as plain files in
  `Channel/Year/Title [id].ext`, so your archive is easy to browse without Horde.
- **Stream without downloading**: play YouTube videos directly and decide later
  whether to keep them. Live streams rewind to the start of the broadcast (up to
  24 hours), and past ones replay their chat beside the video.
- **Player**: theater and mini player modes, picture-in-picture, Chromecast,
  AirPlay, SponsorBlock, chapters, subtitles and YouTube comments, without
  YouTube's ads.
- **Library and channels**: search, tags, playlists, watch history and continue
  watching. Channel pages show what you have next to what you haven't downloaded
  yet.
- **Recommended**: a home feed of new uploads, more of what you like and channels
  you've never seen. You can see and tune how it picks, and importing your YouTube
  history gives it a head start.
- **Ask**: one chat, opened from the top bar on every page, that answers about Horde
  itself (how-to, finding and changing settings, your own library, custom
  CSS), about the video you are watching, or about what YouTube channels said
  in their videos. Channels are indexed from their captions, with no
  download; the search bar finds every moment that mentions your words, and
  a question such as "What does The Car Care Nut say about the 2004 4Runner?"
  gets an answer that cites each point with a link to the moment it was said
  and compares channels that disagree. Asking needs a chat model; searching
  can be turned on without one.
- **Make it yours**: thirteen themes, your own colours, fonts and background
  effects, and a setting for nearly everything, no coding needed.
- **On your phone**: install Horde to the home screen and save videos to watch
  without a connection (needs HTTPS).
- **Multiple users**: everyone gets their own history, recommendations, chats and
  appearance, and the admin decides what each person may do.

The full tour is on the [Features](https://jm-connell.github.io/horde/features/) page.

## Screenshots

![Watch page with the Horde player, AI summary, and related videos](docs/assets/screenshots/player.webp)

[![Ask answering what a channel said, with numbered references to the videos and timestamps](docs/assets/screenshots/ask.webp)](https://jm-connell.github.io/horde/#tour)

![Channel page listing downloaded videos next to uploads that are not downloaded yet](docs/assets/screenshots/channel-feed.webp)

![Subscriptions page listing followed channels](docs/assets/screenshots/subscriptions.webp)

![Download page with URL field, quality, and destination](docs/assets/screenshots/downloads.webp)

![The home page in five of Horde's themes, one diagonal slice each](docs/assets/screenshots/themes.webp)

## Quick start

**On your own computer**, the [desktop app](https://jm-connell.github.io/horde/getting-started/install-desktop/)
(beta) installs from one file on Windows, macOS (Apple silicon) and Linux.

**On a home server or NAS**, use Docker. You need a 64-bit Linux host (x86 or ARM)
with Docker Compose v2 and Git:

```bash
git clone https://github.com/jm-connell/horde.git
cd horde
git checkout -B horde-release "$(git describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-*')"
mkdir -p ~/horde-media ~/horde-data
cp .env.example .env
```

Set these in `.env`:

- `PUID` and `PGID`: the output of `id -u` and `id -g`
- `DOWNLOADS_PATH`: full path of the media folder
- `DATA_PATH`: full path of the data folder. Use a local disk, not a network share,
  and a folder only Horde uses, because it takes ownership of what is inside.

Then start it, open `http://<server-ip>:8686` and create the admin account:

```bash
docker compose up -d
```

Step-by-step guides: [Docker](https://jm-connell.github.io/horde/getting-started/install-docker/),
[TrueNAS / Dockge](https://jm-connell.github.io/horde/getting-started/truenas-dockge/) and
[other platforms](https://jm-connell.github.io/horde/getting-started/other-platforms/) (Unraid, Synology, Proxmox,
Portainer, Windows, macOS, Raspberry Pi).

**Updating:** run `bash update.sh` in the `horde` folder, or set up the **Update
now** button in Settings. Both back up the database first and roll back if the new
version does not start. See [Updating](https://jm-connell.github.io/horde/getting-started/updating/).

**Security:** Horde is meant for a home network or VPN. Before exposing it to the
internet, follow the [internet exposure checklist](https://jm-connell.github.io/horde/ops/internet-exposure/).

## Documentation

Everything is at [jm-connell.github.io/horde](https://jm-connell.github.io/horde/), and at `/wiki/` in your own
Horde. Good places to start:

- [Ask](https://jm-connell.github.io/horde/guides/ask/) and [AI setup](https://jm-connell.github.io/horde/ops/ai-setup/)
- [Environment variables](https://jm-connell.github.io/horde/ops/environment/), for what is set in `.env`
- [YouTube access](https://jm-connell.github.io/horde/ops/youtube-access/), when downloads are blocked
- [Accounts and sign-in](https://jm-connell.github.io/horde/ops/authentication/), including a lost admin password
- [Troubleshooting](https://jm-connell.github.io/horde/ops/troubleshooting/)

## Development

Horde is a FastAPI backend and a React frontend in a single container.
`./start.sh` (Windows: `dev.bat`) runs both from a checkout, at
`http://localhost:5173`. See [Local development](https://jm-connell.github.io/horde/getting-started/local-dev/)
and [`CONTRIBUTING.md`](CONTRIBUTING.md).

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

Copyright (C) 2026 jm-connell. Horde is free software under the
[GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0-only), without any
warranty. You may run, study, change and share it for any purpose, commercial use
included. If you distribute Horde, or let other people use a modified version over
a network, you must make the source of your version available to them under the
same licence. The licences of the third-party software Horde ships are in
[`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).
