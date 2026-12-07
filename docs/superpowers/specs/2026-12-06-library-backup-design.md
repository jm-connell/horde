# Library backup and restore: design

Date: 2026-12-06. Status: approved, implemented.

Refined while building: the passphrase is used only while a restore is staged, where the data part is decrypted; it is not kept in `pending.json` or anywhere else afterwards (the video files are never encrypted).

## Intent

An administrator wants to be able to move Horde to a new machine, or recover after losing one, without rebuilding everything by hand. Today that means copying two Docker volumes while Horde is stopped. The in-app "Backup" section only links to the docs. The only automatic backup is a database copy that lands on the same disk as the database.

The backup should hold everything needed to configure a fresh install exactly as before: accounts, settings, playlists, subscriptions, watch history, notes, tags and the list of videos. It should also hold the video files when the admin chooses to include them. Restoring it into a fresh Horde brings all of that back, then asks whether to download every video again. Videos that cannot be downloaded again are listed, with the reason.

What success looks like: on a new install, an admin opens Horde, chooses **Restore from a backup**, picks the file, and a minute later signs in with their old password. Their library is all there, including videos whose files are not on disk yet. One button queues the downloads, and a report shows what could not come back and why.

## What was found

- `services/backup.py` runs a `nightly-backup` worker. It copies `horde.db` with `VACUUM INTO` into `DATA_DIR/backups/horde-nightly-YYYYMMDD.db` and keeps 7 copies. It is configured only by `HORDE_BACKUP_ENABLED/HOUR/KEEP` and has no UI. `metrics.py` reports its newest file as `horde_last_backup_timestamp_seconds`. The migration runner writes `horde-pre-*.db` copies into the same folder.
- State that is not regenerable lives in `DATA_DIR`: `horde.db` (48 tables), `app_settings.json` (including the AI API keys), `secret_key` (signs media URLs and keys the HMAC of recovery codes), `avatars/`, `fonts/`, `backgrounds/`. `thumbnails/` can be fetched again for YouTube videos but not for imports. `sprites/` and `feed_meta_cache.json` can be regenerated.
- The database holds password hashes (scrypt), TOTP secrets in the clear (by design: "Protect `DATA_DIR` backups") and session rows.
- `videos.file_path` is relative to `DOWNLOADS_DIR`. `videos.thumbnail_path` and `videos.sprite_path` are **absolute** paths into `DATA_DIR`. They break when the new install's `DATA_DIR` differs (Docker `/app/data` versus the desktop app's user folder).
- `VideoStatus` has `downloading | ready | error`, and almost every row is `ready`. Features that need the file (H.264 copies, the comments worker, channel retention, media-server files) filter on `status == ready`. Others (streaming, sprites, AI transcripts) assume the file exists.
- `POST /api/videos/{id}/redownload` already downloads a video again *into its existing row* (`DownloadJob.replace_video_id`). Finalize sets `status = ready` on that row. `_effective_source_url` falls back to the `[id]` token in the file name.
- The scanner never deletes a `ready` row whose file is gone. `cleanup_orphans` only removes review rows.
- `init_db()` upgrades any older database (including pre-Alembic ones) to head and refuses a newer revision. Restoring an old backup can reuse that path.
- The Docker entrypoint `exec`s uvicorn and Compose uses `restart: unless-stopped`. The desktop app restarts a server that exits (`recover()`, at most 3 times in 5 minutes). So "exit and get restarted" works on both supported platforms. A bare `uvicorn` dev run does not restart by itself.
- Uploads have per-route size caps in `security.py` (`HORDE_MAX_UPLOAD_GB`, default 50, for video imports). `services/uploads.py` handles upload storage.
- Notifications (`docs/ops/notifications.md`) have an event list that the Settings screen reads from the server. "Backup failed" fits next to "Update failed".

## Goals

1. **Create a backup** from Settings → System → Backup and download it in the browser, choosing one of three video modes:
   - **No videos** (default): settings, accounts, library data and thumbnails. Small, usually megabytes.
   - **Only videos that can't be downloaded again**: adds the files of videos with no usable source link (imports and uploads).
   - **All videos**: adds every video file. The dialog shows the estimated size of each mode before the admin chooses, and calls out clearly that this mode turns a small backup into one about as large as the library.
2. **Scheduled backups** to a folder Horde can see: a local folder or a mounted network share. Settings: on/off, folder, daily or weekly, hour, how many to keep, and the video mode. Shows the last result, size and any error, plus **Back up now**. These replace today's nightly database copy.
3. **Restore** a backup by uploading the file or by picking one from a folder Horde can see. Available:
   - on the first-run screen of a fresh install (no account exists yet);
   - in Settings → System → Backup for an admin, as "replace everything", with a typed confirmation.
4. **Videos without files come back as "not on disk" entries (option A).** They keep their title, thumbnail, notes, tags, watch history, playlist positions and AI data. They show a "Not on disk" badge and a **Download again** button where a source exists. When the file lands they become normal videos.
5. **After a restore, ask the admin** once: "N videos can be downloaded again (about X GB). Queue them all?" with **Queue all** and **Not now**.
6. **Optional passphrase, off by default.** It protects the secrets in a backup (password hashes, TOTP secrets, the secret key, API keys) when the file is downloaded or written to a shared folder.
7. **Restore report** (Settings → System → Backup → Last restore, and a library filter "Not on disk"). It lists every video that isn't back, with the reason: *can't be downloaded again (imported file, not in the backup)*, *not queued*, *downloading*, or *download failed: \<reason from the job\>*. Actions: **Queue all**, **Retry failed**, **Remove from library**.

## Non-goals

- Merging a backup into an existing library. A restore replaces everything.
- A per-member personal export. This is the admin's whole-server backup. Members already have Takeout import for their YouTube data.
- Checking whether YouTube still has each video at backup time. Videos removed since they were saved show up in the report when their download fails.
- Horde mounting SMB/NFS itself. A network location is a folder the container (or desktop app) can already see.
- General missing-file detection during normal running. Only a restore marks videos "not on disk". (The scanner does flip one back to ready when its file appears, see below.)
- Backing up regenerable things: sprites, H.264 copies, the feed meta cache, the server log, `update/` files, trash contents.
- Encrypting video files. They hold no secrets, and encrypting terabytes on every run would be slow. With a passphrase, only the data part is encrypted.
- Recovering a forgotten passphrase.

## Anti-goals

- A backup that silently leaves data out. Every table travels, including tables added later. That is why it is a database snapshot.
- A restore that can leave the install half-replaced. The previous state is kept until the new one has started cleanly.
- Scheduled backups that copy the whole video library on every run.
- A restore path that lets an unauthenticated visitor replace a running install that has accounts.

## Approaches

1. **Full snapshot (chosen).** A zip holding a `VACUUM INTO` copy of the database, the settings, the secret key, user uploads and thumbnails, a manifest, and the chosen video files. A restore swaps these in and lets `init_db()` upgrade an older schema.
   - Complete by construction. Small code surface. Reuses the migrations.
   - Replace-everything only, and it needs a process restart.
2. **Item-by-item export.** JSON per area, restored row by row through the services.
   - Could merge into an existing library.
   - 48 tables, and every future feature must remember to add itself, or backups quietly lose data. Rejected.

For scheduled backups with videos: **one data archive per run, plus a `media/` mirror folder beside the archives that copies only new or changed files** (chosen). The alternative, one archive with all the videos on every run, rewrites hundreds of GB each time and was rejected. A browser download with videos is still a single archive, built while it streams.

## Design

### The backup file

A plain `.zip` (inspectable with any tool), named `horde-backup-YYYYMMDD-HHMMSS[-videos|-all-videos].zip`:

```text
manifest.json         format version, Horde version, Alembic revision, created_at,
                      mode, the source DATA_DIR, counts (videos, users, playlists),
                      and media: [{file_path, size}] for files this backup includes
                      (in the zip, or in the mirror for a scheduled backup)
horde.db              VACUUM INTO snapshot (deflated)
app_settings.json
secret_key
avatars/  fonts/  backgrounds/  thumbnails/
media/<file_path>     only in the video modes (stored, not deflated); each video's
                      subtitle sidecars (.vtt) travel with it
```

- **With a passphrase**, the zip holds `manifest.json`, `data.enc` and the plain `media/` tree. `data.enc` is an encrypted inner zip of everything else (database, settings, secret key, uploads, thumbnails).
  - The manifest stays readable so the preview and mirror pruning work without the passphrase. It carries counts, versions, the media paths and an `encryption` block (KDF parameters, salt, cipher, chunk size), and nothing secret.
  - Key: `hashlib.scrypt` (stdlib, as for passwords).
  - Cipher: AES-256-GCM from `cryptography` (a new dependency). Fixed-size chunks, each with its own nonce built from a random prefix and a counter, and a final-chunk flag in the associated data. A reordered, truncated or tampered file fails to decrypt instead of restoring partly.
  - A wrong passphrase fails on the first chunk, with "Wrong passphrase".
- `manifest.json` is written **last**, so it records what was actually included: a file that vanished during the backup is skipped and logged, never listed.
- The archive is written as a stream, so a browser download needs no second copy on disk. The only temporary file is the `VACUUM INTO` snapshot. Files over 4 GB need ZIP64, and a test must cover a member written without a known size.
- "Can't be downloaded again" means `_effective_source_url(video)` is `None`. Move that helper into a service so the backup, the report and the redownload route share it.
- The size estimate for each mode comes from `SUM(videos.file_size)` (with a fallback to `stat`) plus the database and the folders.

### Scheduled backups

- They are settings in `app_settings.json` (admin only): `backup_enabled`, `backup_dir`, `backup_frequency` (`daily|weekly`), `backup_hour`, `backup_keep`, `backup_media` (`none|unrecoverable|all`), `backup_passphrase` (empty means off). The API never returns the passphrase, only whether one is set; it is entered twice to set it. "Weekly" means 7 days after the last successful backup, at the chosen hour, so there is no weekday setting. The defaults come from `HORDE_BACKUP_ENABLED/HOUR/KEEP` and `DATA_DIR/backups`, so an install that never opens the page keeps today's behaviour: daily, keep 7, same folder, no videos. The page nudges toward another disk or a share when the folder is inside `DATA_DIR`.
- One worker replaces `nightly-backup` under the same registry name. Old `horde-nightly-*.db` files are left alone and are no longer pruned. The docs say they can be deleted. `horde-pre-*.db` stays with the migration runner.
- A run writes `horde-backup-….zip.part`, then renames it. Then it prunes to `backup_keep` archives.
- **Media mirror** (`<backup_dir>/media/`), for the video modes:
  - A run copies each selected library file whose size or mtime differs (write to a temp name, then rename) and records the paths in that archive's manifest.
  - A mirror file is deleted only when no kept archive's manifest lists it. So restoring from any kept archive finds every file it expects, even after a video was renamed or deleted from the library.
- The folder may be on a network share (the archive is written once, sequentially, so the WAL restriction on `DATA_DIR` does not apply). Check it is writable before saving the setting, and report the reason when it is not.
- On failure: log it, show the error on the page and send the new **Backup failed** notification event (on for new targets). `horde_last_backup_timestamp_seconds` now reports the newest successful scheduled archive.
- **Back up now** runs the same job through the worker, one at a time. A second press while it runs gets a 409.

### Restore

A restore happens in two halves: validate and stage while Horde runs, then swap at the next start.

**1. Choose and validate** (admin route, or the first-run route while no user exists):

- Source:
  - an **upload**, streamed to `DOWNLOADS_DIR/.horde-staging/restore/` (the media volume is usually the large one), capped by `HORDE_MAX_UPLOAD_GB` and refused early when the disk is too full;
  - or **a backup in a folder**: a server path field plus "Look for backups", which lists the archives in it from their manifests. The archive is read in place.
- An encrypted backup asks for its passphrase first. It is decrypted into the staging folder so the checks below run on the plain data, and the passphrase is kept only in the staged `pending.json` (deleted once the restore is applied). The staging folder is removed if the restore is not started.
- Validation, all of it before anything is touched:
  - The zip opens and member names are safe (no absolute paths, no `..`, no links).
  - Every size in the directory is checked against the free space it needs.
  - `manifest.json` has a known format.
  - `horde.db` is present and passes `PRAGMA quick_check`.
  - Its Alembic revision is known: one newer than this install is refused with "Update Horde to \<version\> first".
  - Every `videos.file_path` stays inside `DOWNLOADS_DIR`.
- For a backup read from a folder, the preview also counts how many of the manifest's media files are present in the `media/` mirror beside it.
- The preview shows when it was made, which Horde version made it, the counts, the mode and the size. **Restore** asks for a typed `RESTORE` in Settings, or a plain confirm on the first-run screen.

**2. Stage and restart:**

- Write `DATA_DIR/restore/pending.json` (the source, its checksum, who asked).
- Start a graceful shutdown of this process (the same path SIGTERM takes).
- The page shows "Restoring, Horde is restarting…" and polls `/api/ping`. If Horde has not come back after a while, it says "Start Horde again to finish the restore", which covers a bare dev run.

**3. Apply at startup** (in `lifespan`, after the directories are created; the steps are idempotent and the phase is recorded in `pending.json`, so a crash part way resumes):

1. *Before* `init_db`: move the current `horde.db` (with `-wal`/`-shm`), `app_settings.json`, `secret_key`, `avatars/`, `fonts/`, `backgrounds/` and `thumbnails/` into `DATA_DIR/restore/previous/`, replacing any older one. Then extract the backup's copies into place.
2. `init_db()` upgrades the restored database as usual.
3. Fix-ups, using the models at head:
   - Rewrite `thumbnail_path` from the manifest's old `DATA_DIR` to this one; when it does not resolve, fall back to `thumbnails/<basename>`.
   - Clear `sprite_path`, since sprites regenerate. Audit every other column that holds an absolute `DATA_DIR` path, for example playlist covers and channel avatars.
   - Delete `user_sessions`, so everyone signs in again with their old password.
   - Delete unfinished download jobs, so nothing starts downloading before the admin agrees. Finished job history stays.
   - Drop `trash_entries` whose `.horde-trash` folder does not exist on this install.
   - Mark each video whose file is missing under `DOWNLOADS_DIR` as `status = missing`, and leave the rest `ready`. When restoring over an install that already has media, files the backup does not know about are picked up by the scanner as imports for review, as they are today.
4. Write `DATA_DIR/restore/last-restore.json` (when it ran, which backup, the counts, whether the admin answered the prompt) and remove `pending.json`.
5. If step 1 or 2 fails, put `previous/` back, record the error for the page, and start with the old data. If a later step fails, it is retried at the next start.
6. `previous/` is deleted 7 days after a successful restore (by the backup worker).

Under `HORDE_E2E` the apply step is skipped, like the workers.

**4. Video files from the archive:** a background job (registered worker, progress on the Backup page and in Background activity) copies `media/` into `DOWNLOADS_DIR`. It reads the archive or the mirror next to it. Each row turns `ready` when its file lands, and the staged upload is deleted at the end. Startup does not wait for this, so a 500 GB restore does not hold the server down.

**5. After the restart:**

- The admin's next page load shows the **Restore finished** dialog, once (`last-restore.json` records the answer). It reports the counts and "N videos can be downloaded again (about X GB). Queue them all?" with **Queue all** and **Not now**.
- **Queue all** creates `replace_video_id` jobs through the same code as the redownload route. The quality is the preset closest to the video's old `height_px`, else the default. The existing queue, disk limit and rate-limit pauses apply unchanged.
- Members see nothing special apart from the "Not on disk" entries.

### "Not on disk" videos

- Add `missing` to `VideoStatus`. Add a migration if the column carries a check constraint.
- The library, search and playlists still list these videos. Cards show a muted thumbnail and a "Not on disk" badge.
- The watch page shows "This video's file isn't on this server" instead of the player, with **Download again** (for users with the `download` permission) or the reason it can't be.
- A library filter shows only the "Not on disk" videos.
- Audit every consumer that opens a video's file (streaming, sprites, thumbnails from the file, AI transcripts and embeddings that read media, compat, media-server files, comments, retention, the duplicate finder) and have it skip `missing` rows. Features that already filter on `status == ready` need no change.
- The scanner: when a file appears at a `missing` row's `file_path` (copied back by hand or by the media job), flip it to `ready` instead of importing a duplicate.
- Deleting a missing video uses `delete_video_cascade` as usual. There is no file to remove.

### The restore report

The report is computed live, with no new table: `status = missing` videos joined with their latest `replace_video_id` job. Each video gets one reason:

- *Can't be downloaded again*: there is no source link, and the file was not in the backup.
- *Not queued*: there is no job yet.
- *Downloading*: the job is queued or running.
- *Download failed: \<job error, by `error_kind` where known\>*.

The report paginates (`{items, next_cursor}`) and is grouped by reason with counts. Bulk actions: **Queue all** (not queued), **Retry failed**, **Remove from library** (with a confirm).

### API (admin unless noted; all routes go in the permissions classification)

- `GET /api/backup/estimate` gives the size per mode.
- Downloading is two steps. A plain form post cannot carry the `X-Horde-Request` header, and a passphrase must not sit in a URL.
  - `POST /api/backup/download` takes `{media, passphrase?}` and returns a single-use token valid for 60 seconds. The token is held on the `AppContext`, with the passphrase in memory only.
  - `GET /api/backup/download/{token}` then streams the archive through an ordinary link, so the browser handles a download of any size.
- `GET/PUT /api/backup/settings`, `POST /api/backup/run`, `GET /api/backup/status` (last run, running job, media-copy progress).
- `POST /api/backup/restore/upload`, `POST /api/backup/restore/scan` (folder path → list of backups), `POST /api/backup/restore/preview`, `POST /api/backup/restore/start`.
- The first-run variants of upload, scan, preview and start are allowed only while no user exists, the same gate as `/api/auth/bootstrap`. They are added to `PUBLIC_ROUTES` and refuse with 403 once an account exists.
- `GET /api/backup/restore/last`, `GET /api/backup/restore/report`, `POST /api/backup/restore/queue` (all, or failed only), `POST /api/backup/restore/dismiss`.
- Each route gets a `response_model`, errors use the envelope with codes (`backup_running`, `backup_too_new`, `backup_invalid`, `restore_not_allowed`, `not_enough_space`, `backup_wrong_passphrase`, ...), and `openapi.json` and `schema.d.ts` are regenerated.

### UI

- **Settings → System → Backup** replaces the text section:
  - **Create backup**: a dialog with the three modes and their estimated sizes. The "All videos" option has an explicit size warning. An unchecked **Protect with a passphrase** box reveals two passphrase fields and the warning "Without this passphrase the backup can't be restored. Horde can't recover it."
  - **Automatic backups**: the settings above (including the same optional passphrase), last result, **Back up now**.
  - **Restore**: upload or folder, then preview, then a typed confirm.
  - **Last restore**: the report.
- **First-run screen** (`CreateAdmin`): a secondary "Moving from another Horde? Restore from a backup" link to the same restore flow.
- **Restore finished** dialog, the library "Not on disk" filter and badge, and the watch page's not-on-disk state.
- Follow `DESIGN.md` and `PRODUCT.md`. Update `DESIGN.md` only if a new component pattern appears.

### Security

- Backups contain password hashes, TOTP secrets, the secret key and API keys. Creating, downloading, configuring and restoring are admin-only (or first-run only).
  - Without a passphrase, the page says to treat the file like a password.
  - With one, the scheduled-backup passphrase lives in `app_settings.json` like the API keys. It protects copies outside `DATA_DIR`, not `DATA_DIR` itself.
  - Passphrases are never logged and never returned by the API.
- Every archive is untrusted input:
  - guard against zip-slip, links and absolute names;
  - check sizes against free space before extracting;
  - extract only into known destinations;
  - `quick_check` the database;
  - refuse a newer schema;
  - check that `file_path` stays inside `DOWNLOADS_DIR`;
  - load `app_settings.json` through the normal validation.
- A folder path given to the scan route is read only, never written, and only `.zip` files with a valid manifest are listed.
- This touches auth (public first-run routes), uploads, file writes and data replacement, so it gets an independent security-minded review before merge.

### Docs and records

- Rewrite `docs/ops/backup-restore.md` around the feature, keeping the volume-snapshot advice for people who prefer it.
- Update `docs/settings/system.md`, `docs/ops/environment.md`, `docs/ops/notifications.md`, `docs/features.md`, `.env.example` and `README.md` if it mentions backups.
- New ADR: "Backups are database snapshots; restore swaps at startup".

### Tests

- **Backend `TestClient`:**
  - create and download a backup in each mode, then open it and check its members;
  - restore into a fresh app via staged `pending.json` and a simulated restart (call the apply function, then `init_db`): accounts, settings, history and playlists come back, sessions are gone, missing videos are marked, thumbnail paths are rewritten;
  - an older-revision backup upgrades, a newer one is refused;
  - zip-slip, a symlink member, a bad manifest, a corrupt database and a `file_path` escape are all rejected;
  - first-run routes are refused once a user exists;
  - permissions classification;
  - the scheduled worker with a fake clock, keep/prune, and mirror pruning by manifest references;
  - the report reasons;
  - Queue all creates `replace_video_id` jobs;
  - the scanner flips a missing row to ready.
- **Unit:** ZIP64 streaming with a member over 4 GB (a sparse file).
- **Encryption:**
  - round trip;
  - a wrong passphrase gives `backup_wrong_passphrase`;
  - truncated, reordered and bit-flipped ciphertext all fail cleanly with nothing applied;
  - the manifest holds no secret;
  - the settings API never returns the passphrase.
- **Playwright:** create a backup in Settings and see the download start; the not-on-disk badge, filter and watch-page state from seeded data; the Restore finished dialog with Queue all.

## Decided in conversation

- Full snapshot over an item-by-item export.
- Videos without files come back as "not on disk" entries (option A).
- Three video modes: none, only those that can't be downloaded again, all.
- A restore report listing what didn't come back and why.
- Scheduled backups to a local or network folder Horde can see, with a `media/` mirror for the video modes.
- An optional passphrase, off by default.

## Calls made in this design (not discussed)

- The file is a plain `.zip`.
- Encryption: scrypt for the key, chunked AES-256-GCM, `cryptography` as the one new dependency (update `requirements.lock` and `THIRD-PARTY-NOTICES.md`). The manifest stays readable, and videos are never encrypted.
- Thumbnails are included in every mode. Imports' thumbnails can't be fetched again, and they make "not on disk" entries look right.
- Subtitle sidecars travel with their video.
- After a restore, everyone signs in again (sessions are cleared). Unfinished downloads from the old install are dropped.
- Scheduled backups replace the nightly database copy, with the same defaults until the admin changes them. "Weekly" means 7 days after the last success.
- Restore from a folder path is also offered on the first-run screen, only while no account exists, under the same trust as creating the first admin.
- The old install's state is kept for 7 days after a restore.
- "Queue all" re-downloads at the quality closest to each video's old height.

## Left to the builder

- Module layout (`services/backup/` package: archive, schedule, restore, report), schema names and the exact wording of copy.
- How the process triggers its own graceful shutdown.
- The quality-preset mapping from `height_px`.
- Whether a manual **Back up now** and a browser download share one "one at a time" lock.
- Checking that `cryptography` installs in the desktop builds (it ships wheels for Windows, macOS and Linux).
- Checking that the desktop app restarts the server after a restore exit without a crash notice. If it shows one, add a marker file the shell reads.
- Settings that name hardware (encoders, GPU) come over as they are. Check that the existing code copes when the new machine lacks that hardware.
