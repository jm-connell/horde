# 0057: Backups are database snapshots; restore swaps at startup

Status: Accepted

## Context

Moving Horde to a new machine meant copying two Docker volumes while it was stopped, and the only automatic backup was a nightly copy of the database on the same disk as the database. Administrators wanted a backup they can download or write to another disk on a schedule, and restore on a fresh install, with or without the video files, after which the videos can be downloaded again.

Two shapes were weighed:

- **An item-by-item export**: JSON per area, restored row by row through the services. It could merge into an existing library. But the database has 48 tables, and every future feature would have to remember to add itself, or backups would quietly lose data.
- **A full snapshot**: the database copied with `VACUUM INTO` while Horde runs, plus the settings, the secret key, the uploads and the thumbnails, in one zip. Complete by construction, and an older backup is upgraded by the migrations Horde already runs at startup. It can only replace everything.

Replacing a live SQLite database, its settings and its secret key under a running process is not safe: open connections, caches and workers all hold the old state.

## Decision

- **A backup is a snapshot.** A plain zip: `horde.db` (`VACUUM INTO`), `app_settings.json`, `secret_key`, `avatars/`, `fonts/`, `backgrounds/`, `thumbnails/`, `model-tests/`, optionally `media/<file_path>` for video files, and `manifest.json`, written last so it lists only what was included. It is written as a stream, so a browser download needs no second copy on disk.
- **Video files are optional**, in three modes: none, only those that can't be downloaded again (no source link), or all. Scheduled backups with videos keep a `media/` mirror beside the archives and copy only new or changed files; a mirror file is deleted only when no kept archive lists it.
- **An optional passphrase** encrypts the data part (`data.enc`: scrypt key, chunked AES-256-GCM, a final-chunk flag in the associated data). The manifest and the video files stay readable.
- **A restore is validated and staged while Horde runs, then swapped at the next start.** The checks (safe member names, free space, `quick_check`, a known and not newer schema, paths inside `DOWNLOADS_DIR`) all run before anything changes. Starting the restore records `pending.json` and stops the process the way SIGTERM does; Docker's restart policy and the desktop app start it again. Before `init_db`, the live data moves to `restore/previous/` and the staged data into place; a failure puts it back and records the error. After `init_db`, fix-ups run: thumbnail paths are rewritten to this `DATA_DIR`, sessions and unfinished downloads are dropped, and videos whose file is absent become `status = missing`.
- **Videos without a file stay in the library as "not on disk"**, keeping everything attached to them, until a download or the copy-back of the backup's files brings the file.
- **The restore routes are admin-only**, except while no account exists: then the first-run variants are open, under the same trust as creating the first administrator.

## Consequences

- Every table travels, including tables added later, with no per-feature work.
- A restore always replaces everything; merging two libraries is not possible.
- A restore needs a process restart. A bare `uvicorn` run has to be started again by hand.
- The data a restore replaced is kept for 7 days in `DATA_DIR/restore/previous/`, so a mistaken restore can be undone by hand.
- A backup holds password hashes, two-factor secrets, the secret key and API keys. Without a passphrase it must be treated like a password; a forgotten passphrase cannot be recovered.
- Scheduled backups replace the nightly database copy; old `horde-nightly-*.db` files are left for the administrator to delete.
