#!/usr/bin/env bash
set -euo pipefail

# Run as the UID/GID that owns the TrueNAS dataset so written files are
# accessible over SMB and not root-owned. Defaults match the common first
# non-system user on TrueNAS SCALE.
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

DATA_DIR="${DATA_DIR:-/app/data}"
DOWNLOADS_DIR="${DOWNLOADS_DIR:-/downloads}"
YTDLP_PYLIB="${YTDLP_PYLIB:-$DATA_DIR/pylib}"
BUILD_INFO="${BUILD_INFO_FILE:-/app/BUILD_INFO}"

log() {
  echo "horde-entrypoint: $*"
}

# True when $1 is empty (ignoring what an OS leaves on a fresh disk or share) or
# holds an entry Horde creates there: the database, app_settings.json, the
# signing key, or the folders made on first start (this script's thumbnails/,
# Paths.ensure()'s sprites/ and avatars/). Generic names such as backups/ or
# fonts/ are left out: a parent folder could hold those by chance.
looks_like_horde_data() {
  local name
  for name in horde.db horde.db-wal horde.db-shm app_settings.json secret_key \
    thumbnails sprites avatars; do
    [[ -e "$1/$name" ]] && return 0
  done
  # cookies.txt: the docs say to save the yt-dlp cookie file here, and some do
  # that before the first start.
  [[ -z "$(find "$1" -mindepth 1 -maxdepth 1 ! -name lost+found ! -name .DS_Store \
    ! -name Thumbs.db ! -name @eaDir ! -name cookies.txt -print -quit 2>/dev/null || true)" ]]
}

# Started as a non-root user (`docker run --user`, TrueNAS Apps): there is no
# privilege to create accounts, chown or switch users, so the app runs as the
# user the container was started as and PUID/PGID are ignored. Whoever started
# it (the host, or TrueNAS's permissions step) owns the folders.
if [[ "$(id -u)" -ne 0 ]]; then
  root_start=0
  if [[ "$PUID:$PGID" != "$(id -u):$(id -g)" ]]; then
    log "started as $(id -u):$(id -g), not root: running as that user, PUID/PGID ($PUID:$PGID) do not apply."
  fi
  PUID="$(id -u)"
  PGID="$(id -g)"
  as_app() { "$@"; }
else
  root_start=1
  as_app() { gosu "$PUID:$PGID" "$@"; }
fi

if [[ "$root_start" -eq 1 ]]; then
  if ! [[ "$PUID" =~ ^[0-9]+$ && "$PGID" =~ ^[0-9]+$ ]]; then
    log "PUID and PGID must be numeric (got PUID='$PUID' PGID='$PGID')." >&2
    exit 1
  fi

  # Running the app as root makes every downloaded file root-owned on the host
  # and removes a layer of containment. Allow it only when explicitly requested.
  if [[ "$PUID" -eq 0 || "$PGID" -eq 0 ]]; then
    if [[ "${HORDE_ALLOW_ROOT:-}" != "1" ]]; then
      log "refusing to run as root (PUID=$PUID PGID=$PGID)." >&2
      log "Set PUID/PGID to the owner of your media dataset (see .env.example)," >&2
      log "or set HORDE_ALLOW_ROOT=1 if you really want the app to run as root." >&2
      exit 1
    fi
    log "WARNING: HORDE_ALLOW_ROOT=1, running the app as root."
  fi

  # Create the runtime group/user if they do not already exist.
  if ! getent group "$PGID" >/dev/null 2>&1; then
    groupadd -g "$PGID" horde
  fi
  if ! getent passwd "$PUID" >/dev/null 2>&1; then
    useradd -u "$PUID" -g "$PGID" -M -s /usr/sbin/nologin horde
  fi

  mkdir -p "$DATA_DIR" "$DOWNLOADS_DIR"

  # Own the persistent data dir, but only walk it when something is wrong: the
  # top-level owner differs (first start, or PUID/PGID changed) or a cheap probe
  # finds any file inside with a different owner or group (for example a horde.db
  # restored as root by a rollback, which would leave the app with a read-only
  # database). A recursive chown on every start is slow on large thumbnail
  # caches. Downloads are left alone: the host owns that mount.
  current_owner="$(stat -c '%u:%g' "$DATA_DIR")"
  # `|| true`: a file vanishing mid-walk makes find exit non-zero; an empty result
  # then simply means "nothing found" and must not abort the start.
  stray="$(find "$DATA_DIR" -xdev \( ! -user "$PUID" -o ! -group "$PGID" \) -print -quit 2>/dev/null || true)"
  if [[ "$current_owner" != "$PUID:$PGID" || -n "$stray" ]]; then
    # A DATA_PATH swapped with the media path, or set to a parent folder, would
    # hand everything in it to PUID:PGID. Only re-own a folder that is empty
    # (OS droppings aside) or holds something Horde itself creates there.
    if [[ "${HORDE_DATA_ADOPT:-}" != "1" ]] && ! looks_like_horde_data "$DATA_DIR"; then
      log "$DATA_DIR (DATA_PATH on the host) contains other files and is not a Horde data folder." >&2
      log "Starting would change the owner of everything in it to $PUID:$PGID, so Horde stopped without touching it." >&2
      log "Point DATA_PATH in .env at an empty folder used only by Horde, or, if this really is the intended folder, set HORDE_DATA_ADOPT=1 once." >&2
      exit 1
    fi
    log "chown -R $PUID:$PGID $DATA_DIR (top level was $current_owner${stray:+, e.g. $stray})"
    if ! chown -R "$PUID:$PGID" "$DATA_DIR"; then
      log "WARNING: could not chown $DATA_DIR; the app may be unable to write there." >&2
    fi
  fi
  fix_hint="sudo chown -R $PUID:$PGID <DOWNLOADS_PATH>, or set PUID/PGID in .env to the folder's owner"
else
  # Nothing here can repair ownership, and the app cannot run without its
  # database, so an unwritable data folder stops the start with the fix.
  if ! mkdir -p "$DATA_DIR" 2>/dev/null || ! test -w "$DATA_DIR"; then
    log "$DATA_DIR (the data folder) is not writable by $PUID:$PGID, so Horde cannot start." >&2
    log "Fix it on the host: sudo chown -R $PUID:$PGID <data folder>, or start the container as the folder's owner." >&2
    exit 1
  fi
  mkdir -p "$DOWNLOADS_DIR" 2>/dev/null || true
  fix_hint="sudo chown -R $PUID:$PGID <DOWNLOADS_PATH>, or start the container as the folder's owner"
fi
# The media folder is the host's to own, so it is only checked: an unwritable
# one is the usual first-run mistake, and downloads would fail only later.
if ! as_app test -w "$DOWNLOADS_DIR"; then
  log "WARNING: $DOWNLOADS_DIR (DOWNLOADS_PATH on the host) is not writable by $PUID:$PGID, so downloads will fail." >&2
  log "Fix it on the host: $fix_hint." >&2
fi
# Subdirectories are created as the runtime user so they never end up root-owned.
if ! as_app mkdir -p "$DATA_DIR/thumbnails"; then
  log "WARNING: could not create $DATA_DIR/thumbnails as $PUID:$PGID." >&2
fi

# Opt-in: install the newest yt-dlp into the data volume so a YouTube breakage
# can be fixed with a container restart instead of an image rebuild. Failure is
# never fatal: the yt-dlp baked into the image keeps working.
ytdlp_version() {
  # Print the yt-dlp version found with the given PYTHONPATH prefix ("" = baked only).
  python -I -c '
import importlib.metadata as m, sys
sys.path[:0] = [p for p in sys.argv[1:] if p]
print(m.version("yt-dlp"))' "$1" 2>/dev/null || true
}

version_lt() {
  # True when dotted-numeric version $1 is older than $2.
  python -c '
import re, sys
key = lambda v: tuple(int(n) for n in re.findall(r"\d+", v)[:4])
sys.exit(0 if key(sys.argv[1]) < key(sys.argv[2]) else 1)' "$1" "$2"
}

update_ytdlp() {
  local staging="${YTDLP_PYLIB}.new" baked have fresh
  local limit="${YTDLP_UPDATE_TIMEOUT_SEC:-45}"
  baked="$(ytdlp_version "")"
  rm -rf "$staging"
  log "YTDLP_AUTO_UPDATE=1: checking for a newer yt-dlp (baked: ${baked:-unknown}, ${limit}s limit)"
  # The limit is part of the start-up time `update.sh` waits for, so it stays
  # well under HORDE_HEALTH_TIMEOUT_SEC. Wheels only: never run a build script.
  # yt-dlp-ejs (the challenge-solver scripts) moves with it: a newer yt-dlp
  # refuses older scripts, which would cost live streams their 1440p/2160p.
  if as_app env HOME=/tmp timeout "$limit" \
       pip install --quiet --disable-pip-version-check --upgrade --no-deps \
       --only-binary=:all: --retries 1 --timeout 15 \
       --target "$staging" yt-dlp yt-dlp-ejs; then
    fresh="$(ytdlp_version "$staging")"
    if [[ -n "$baked" && -n "$fresh" ]] && version_lt "$fresh" "$baked"; then
      log "ignoring yt-dlp $fresh from PyPI: older than the baked $baked"
      rm -rf "$staging"
    else
      rm -rf "$YTDLP_PYLIB"
      mv "$staging" "$YTDLP_PYLIB"
      log "yt-dlp from $YTDLP_PYLIB: ${fresh:-unknown}"
      return 0
    fi
  else
    log "WARNING: yt-dlp update failed (offline?); continuing." >&2
    rm -rf "$staging"
  fi
  # A leftover copy older than the one baked into a newer image would shadow it.
  if [[ -d "$YTDLP_PYLIB" ]]; then
    have="$(ytdlp_version "$YTDLP_PYLIB")"
    if [[ -n "$baked" && -n "$have" ]] && version_lt "$have" "$baked"; then
      log "discarding stale $YTDLP_PYLIB ($have is older than baked $baked)"
      rm -rf "$YTDLP_PYLIB"
    fi
  fi
  return 0
}

if [[ "${YTDLP_AUTO_UPDATE:-}" == "1" ]]; then
  update_ytdlp
  if [[ -d "$YTDLP_PYLIB" ]]; then
    export PYTHONPATH="$YTDLP_PYLIB${PYTHONPATH:+:$PYTHONPATH}"
  fi
fi

# HORDE_TRUSTED_PROXIES is matched against the address a connection really comes
# from. uvicorn replaces that address with the forwarded one for a proxy on
# 127.0.0.1 before the app sees it, so it is told to leave the headers alone;
# the app reads them itself.
if [[ -n "${HORDE_TRUSTED_PROXIES:-}" ]]; then
  export UVICORN_PROXY_HEADERS="${UVICORN_PROXY_HEADERS:-false}"
fi

log "uid=$PUID gid=$PGID data=$DATA_DIR downloads=$DOWNLOADS_DIR"
if [[ -r "$BUILD_INFO" ]]; then
  while IFS= read -r line; do
    log "build: $line"
  done < "$BUILD_INFO"
fi

if [[ "$root_start" -eq 1 ]]; then
  exec gosu "$PUID:$PGID" "$@"
fi
exec "$@"
