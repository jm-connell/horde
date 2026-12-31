# Third-party notices

Horde's Docker image and desktop app include or install the software below. Each project keeps its own licence. The licences were read from each package's own metadata or licence file; the version is the one pinned in this repository, so check the linked project for the current terms.

| Component | Version | Licence | Where it is used | Source |
|-----------|---------|---------|------------------|--------|
| FFmpeg, as jellyfin-ffmpeg | 7.1.4-3 in the desktop app; `jellyfin-ffmpeg7` from the Jellyfin repository in the Docker image | GNU GPL v3 (the GPL builds) | Remuxing, conversion, thumbnails and sprites; run as a separate program | [jellyfin/jellyfin-ffmpeg](https://github.com/jellyfin/jellyfin-ffmpeg) (FFmpeg itself: [ffmpeg.org](https://ffmpeg.org/download.html)) |
| yt-dlp | 2026.11.23 | The Unlicense | Downloads, previews and metadata | [yt-dlp/yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| bgutil-ytdlp-pot-provider (Python plugin) | 2.0.2 | GNU GPL v3 | Installed in the Docker image and the desktop app so yt-dlp can use the token service | [Brainicism/bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) |
| bgutil-ytdlp-pot-provider (token server) | 2.0.2 | GNU GPL v3 | The separate `bgutil-pot` container that `docker-compose.yml` pulls; bundled in the desktop app | [Brainicism/bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) |
| Deno | 2.9.8 | MIT | JavaScript runtime that yt-dlp uses for some YouTube formats; run as a separate program | [denoland/deno](https://github.com/denoland/deno) |
| Shaka Player | 5.3.x | Apache-2.0 | In-browser DASH playback | [shaka-project/shaka-player](https://github.com/shaka-project/shaka-player) |
| Oxanium font (`@fontsource/oxanium`) | 5.3.0 | SIL Open Font License 1.1 | The interface font | [fontsource/font-files](https://github.com/fontsource/font-files/tree/main/fonts/google/oxanium) |
| Swagger UI (`swagger-ui-dist`) | 5.36.0 | Apache-2.0 | The API reference at `/docs` | [swagger-api/swagger-ui](https://github.com/swagger-api/swagger-ui) |
| React | 19.x | MIT | The web interface | [facebook/react](https://github.com/facebook/react) |
| FastAPI | 0.165.0 | MIT | The API server | [fastapi/fastapi](https://github.com/fastapi/fastapi) |
| SQLModel | 0.0.50 | MIT | Database models | [fastapi/sqlmodel](https://github.com/fastapi/sqlmodel) |
| SQLAlchemy | 2.1.4 | MIT | Database access | [sqlalchemy/sqlalchemy](https://github.com/sqlalchemy/sqlalchemy) |
| Alembic | 1.20.1 | MIT | Database migrations | [sqlalchemy/alembic](https://github.com/sqlalchemy/alembic) |
| Uvicorn | 0.54.0 | BSD-3-Clause | The web server process | [encode/uvicorn](https://github.com/encode/uvicorn) |
| cryptography | 51.0.1 | Apache-2.0 or BSD-3-Clause | Encrypts backups made with a passphrase | [pyca/cryptography](https://github.com/pyca/cryptography) |
| Material for MkDocs | 9.8.2 | MIT | Builds this documentation, which Horde ships as built pages | [squidfunk/mkdocs-material](https://github.com/squidfunk/mkdocs-material) |
| Ollama | image pinned in `docker-compose.yml` | MIT | Optional, in a separate container started only with `--profile ai` | [ollama/ollama](https://github.com/ollama/ollama) |
| Magic UI components (vendored, adapted) | Progressive blur from the registry copy of 2025-09-24 (commit `a45689e`); progress ring from commit `1ac985a` (2026-11-08) | MIT | The phone tab bar's progressive blur (`frontend/src/components/ProgressiveBlur.tsx`) and the download progress ring (`frontend/src/components/AnimatedCircularProgressBar.tsx`) | [magicuidesign/magicui](https://github.com/magicuidesign/magicui) |

The desktop app also includes a CPython runtime from [python-build-standalone](https://github.com/astral-sh/python-build-standalone) (Python Software Foundation License). Its own `licenses/THIRD-PARTY.txt` lists the programs bundled in that build, with their licence texts.

The complete lists of dependencies are [`backend/requirements.lock`](backend/requirements.lock) and [`frontend/package-lock.json`](frontend/package-lock.json). Each package is under its own licence. Horde's own code is under the GNU Affero General Public License v3.0, in the [LICENSE](LICENSE) file.

Where a component's licence requires its source to be available, the link in the table is where to get it. ffmpeg and the token server run as separate programs and are not modified by Horde.
