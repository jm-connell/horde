# Library Backup and Restore Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An administrator can download or schedule a backup of the whole Horde install (optionally with video files and an optional passphrase), restore it into a fresh or existing install, and get back every video, either from the backup or by queuing downloads again, with a report of what could not come back.

**Architecture:**
- A backup is a zip: a `VACUUM INTO` database snapshot, the settings, the secret key, uploads, thumbnails, a manifest and the chosen video files. The data part can be encrypted.
- A restore is validated and staged while Horde runs. The process then exits, and at the next start the files are swapped before `init_db()` upgrades them.
- Videos whose files are absent become `VideoStatus.missing` rows, which the existing `replace_video_id` redownload fills in.
- Scheduled backups replace the nightly worker. They write one archive per run plus an incremental `media/` mirror.

**Tech Stack:** FastAPI, SQLModel/SQLite, Alembic, `zipfile` (streaming, ZIP64), `hashlib.scrypt` plus AES-256-GCM from `cryptography`, React 18 + TanStack Query + Tailwind, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-06-library-backup-design.md`

## Global Constraints

- Follow `CLAUDE.md`:
  - routers stay thin and logic lives in services;
  - every new route declares a `response_model` and uses the `{detail, code}` envelope;
  - new routes are classified in `tests/test_permissions.py`;
  - no new module-level mutable state; hold state on `AppContext`;
  - every `# noqa` / `eslint-disable` has a reason;
  - `mypy` stays at zero errors;
  - after any API change, regenerate `backend/openapi.json` (`cd backend && PYTHONPATH=. python -m app.export_openapi openapi.json`) and `frontend/src/api/schema.d.ts` (`cd frontend && npm run gen:api`).
- Video modes are exactly `"none" | "unrecoverable" | "all"`. The UI labels are "No videos", "Only videos that can't be downloaded again" and "All videos".
- "Can't be downloaded again" means `effective_source_url(video) is None`.
- Backup file names: `horde-backup-YYYYMMDD-HHMMSS.zip`, `…-videos.zip` (unrecoverable), `…-all-videos.zip` (all).
- Default scheduled-backup settings, seeded from the env when unsaved:
  - `enabled` from `HORDE_BACKUP_ENABLED` (default on);
  - `dir` = `DATA_DIR/backups`;
  - `frequency` = `daily`;
  - `hour` from `HORDE_BACKUP_HOUR` (default 4);
  - `keep` from `HORDE_BACKUP_KEEP` (default 7, range 1–3650);
  - `media` = `none`;
  - `passphrase` = `""`.
- `previous/` (the pre-restore state) is deleted 7 days after a successful restore.
- Passphrases are never logged, never returned by the API and never put in a URL.
- Admin routes that read or replace whole-server secrets (create a download token, change backup settings, start a restore) also need `require_recent_auth`. The frontend's `ReauthContext` already handles `reauth_required`.
- **The test environment needs Python 3.14.** The container's `python3` is 3.13. Use `uv venv --python 3.14 $SCRATCH/venv314 && VIRTUAL_ENV=$SCRATCH/venv314 uv pip install -r backend/requirements.lock -r backend/requirements-dev.txt`, then run `pytest`, `mypy` and `ruff` with that interpreter. Never commit the hook's `frontend/package-lock.json` change.
- Playwright in this container: video off via an untracked `frontend/playwright.local.config.ts`, `PW_CHROMIUM_EXECUTABLE=/opt/pw-browsers/chromium`, `E2E_PYTHON=<venv>/bin/python`, `--trace off`.

## Review Focus

1. **A backup made by Docker (`/app/data`) restored on the desktop app (a Windows user folder).** Thumbnails must still show and no stored path may point at the old machine. The test is in Task 5.
2. **An encrypted backup whose last chunk was cut off by an interrupted copy to a network share.** The restore must refuse with `backup_invalid` before touching anything, never restore part of it. The test is in Task 3.
3. **A browser download cancelled half way, or a scheduled run interrupted.** No temp snapshot, `.part` file or half-written archive may be left counting toward `keep`, and the next run must work. The tests are in Tasks 2 and 7.
4. **Restoring over an install that already has videos in `DOWNLOADS_DIR` that the backup doesn't know about.** Those files are not deleted, and they show up as imports to review. The test is in Task 5.
5. **"Queue all" on thousands of missing videos.** It enqueues in one request without one HTTP call per video, and it skips videos that already have an active `replace_video_id` job, so pressing it twice does not double-queue. The test is in Task 8.

---

### Task 1: The "not on disk" video state

**Files:**
- Modify: `backend/app/models.py:29-33` (add `missing` to `VideoStatus`)
- Modify: `backend/app/services/paths.py` (add `effective_source_url`)
- Modify: `backend/app/api/videos.py:686-694` (delete `_effective_source_url`, import the new one), plus the `list_videos` query parameter
- Modify: `backend/app/services/library.py:242` (`query_videos`)
- Modify: `backend/app/services/scanner.py` (ingest of a path that belongs to a missing row)
- Modify: every consumer the audit below finds
- Test: `backend/tests/test_missing_videos.py`

**Interfaces:**
- Produces:
  - `VideoStatus.missing = "missing"`;
  - `effective_source_url(video: Video) -> str | None` in `app/services/paths.py`;
  - `query_videos(..., missing_only: bool = False)`;
  - `GET /api/videos?missing=true`;
  - the stream route returns 404 code `video_file_missing` for a missing row.

- [ ] **Step 1: Write the failing tests** in `tests/test_missing_videos.py`:
  - `test_effective_source_url_uses_the_source_then_the_file_name_id`:
    - `source_url=" https://x.test/v "` gives `"https://x.test/v"`;
    - no source with `file_path="A/2024/T [abcdefghijk].mp4"` gives `"https://www.youtube.com/watch?v=abcdefghijk"`;
    - `file_path="imports/clip.mp4"` gives `None`.
  - `test_library_lists_missing_videos_and_filters_them(client, add_video)`: one ready and one `status=VideoStatus.missing`. `GET /api/videos` returns both, each with its `status`. `GET /api/videos?missing=true` returns only the missing one.
  - `test_continue_watching_skips_missing_videos(client, add_video, set_watch, admin_user)`: a missing video with 60 s watched is absent from `?continue_watching=true`.
  - `test_streaming_a_missing_video_is_404_video_file_missing(client, add_video)`: the stream URL returns 404 with `code == "video_file_missing"`.
  - `test_scanner_turns_a_missing_row_ready_when_its_file_appears(init_db, add_video)`: a missing row at `A/2024/T [abcdefghijk].mp4`. Write the file, call the scanner's ingest for that path, then check the row is `ready` with the same `id` and that `SELECT COUNT(*) FROM videos` is still 1.
  - `test_redownload_of_a_missing_video_queues_a_replace_job(client, add_video)`: `POST /api/videos/{id}/redownload` with `{"quality_preset": "best"}` returns 200, and a `DownloadJob` exists with `replace_video_id == id`.
- [ ] **Step 2: Run** `pytest tests/test_missing_videos.py -v`. Expected: FAIL (`missing` is not a `VideoStatus` member; `effective_source_url` cannot be imported).
- [ ] **Step 3: Implement:**
  - Add the enum member, move the helper (same body) and add the `missing_only` filter: `Video.status == VideoStatus.missing`.
  - In `continue_watching`, add `Video.status != VideoStatus.missing`.
  - In the list route, add `missing: bool = False`, passed through as `missing_only`.
  - In the stream route of `api/video_media.py`, raise `CodedHTTPException(404, "This video's file isn't on this server", "video_file_missing")` before opening the file.
  - In the scanner's ingest of an existing row: when the row is `missing`, set `ready`, refresh `file_size`, then run the same probe path a new file gets.
- [ ] **Step 4: Audit file consumers.** Run `grep -rn "downloads / \|get_paths().downloads /\|\.file_path" app/services app/api | grep -v tests`. Every place that opens a library video's file, and is not already guarded by `status == VideoStatus.ready`, must skip `missing` rows. That covers at least: sprites, AI transcript and embedding jobs that read media, `compat_rendition` enqueue paths, `media_sidecars`, `duplicate_groups`, thumbnail-from-file, `channel_retention` deletion, `video_transcode`. Add a guard and a one-line comment in each. Re-run Step 2's command to confirm nothing else broke: `pytest tests/test_missing_videos.py tests/test_api_videos*.py tests/test_scanner*.py -q`.
- [ ] **Step 5: Check the schema.** Run `pytest tests/test_database_migrate.py -q`. Expected: PASS, because the baseline column is `sa.Enum(...)` without a check constraint and is stored as VARCHAR(11). If it reports drift, add a revision `0040_video_missing_status` with `alembic revision --autogenerate`, against a scratch `DATA_DIR`.
- [ ] **Step 6: Run** `pytest tests/test_missing_videos.py -v`. Expected: PASS.
- [ ] **Step 7: Commit:** `git commit -m "Add a not-on-disk video status for restored libraries"`

### Task 2: Writing a backup archive

**Files:**
- Move: `backend/app/services/backup.py` → `backend/app/services/backup/nightly.py` (`git mv`). Update the imports in `app/main.py:82`, `app/services/metrics.py:32` and `tests/test_backup.py`.
- Create: `backend/app/services/backup/__init__.py` (docstring only)
- Create: `backend/app/services/backup/archive.py`
- Test: `backend/tests/test_backup_archive.py`

**Interfaces:**
- Consumes: `effective_source_url` (Task 1).
- Produces, in `app/services/backup/archive.py`:
  - `MediaMode = Literal["none", "unrecoverable", "all"]`
  - `FORMAT_VERSION = 1`
  - `@dataclass MediaEntry(file_path: str, size: int)`. `file_path` is relative to `DOWNLOADS_DIR`, in POSIX form, and covers the video and each subtitle sidecar.
  - `@dataclass Manifest`, with fields: `format`, `horde_version`, `schema_revision`, `created_at: datetime`, `mode: MediaMode`, `data_dir: str`, `counts: dict[str, int]` (`videos`, `users`, `playlists`, `unrecoverable`), `media: list[MediaEntry]`, `media_in_archive: bool`, `encryption: dict | None`. Also `to_json() -> bytes` and `@classmethod from_json(raw: bytes) -> Manifest`, which raises `BackupInvalid`.
  - `class BackupInvalid(ValueError)`
  - `@dataclass ModeEstimate(bytes: int, videos: int)`
  - `estimate(engine: Engine, paths: Paths) -> dict[MediaMode, ModeEstimate]`
  - `select_media(session: Session, mode: MediaMode) -> list[MediaEntry]`
  - `write_archive(out: BinaryIO, *, engine: Engine, paths: Paths, mode: MediaMode, passphrase: str | None = None, media_in_archive: bool = True, cancel: threading.Event | None = None) -> Manifest`
  - `stream_archive(**same kwargs as write_archive except out) -> Iterator[bytes]`
  - `archive_name(mode: MediaMode, when: datetime) -> str`
- Data members: `horde.db`, `app_settings.json`, `secret_key`, `avatars/**`, `fonts/**`, `backgrounds/**`, `thumbnails/**`, deflated. Media goes under `media/<file_path>`, stored. `manifest.json` is written last.

- [ ] **Step 1: Write the failing tests** in `tests/test_backup_archive.py`. Each opens the result with `zipfile.ZipFile(io.BytesIO(...))`:
  - `test_data_only_backup_holds_the_database_settings_key_and_uploads(init_db, add_video)`:
    - the names include `horde.db`, `app_settings.json`, `secret_key`, `thumbnails/1.jpg` (write one first), `manifest.json`;
    - nothing starts with `media/`;
    - `Manifest.from_json(zf.read("manifest.json")).counts["videos"] == 1`;
    - the `horde.db` member opens with `sqlite3` and has 1 row in `videos`.
  - `test_unrecoverable_mode_includes_only_videos_without_a_source(init_db, add_video)`:
    - one YouTube video (`write_file=True`) and one import at `imports/a.mp4` (`write_file=True`, no `[id]`);
    - the media names are exactly `["media/imports/a.mp4"]`, and `manifest.media == [MediaEntry("imports/a.mp4", 256)]`.
  - `test_all_mode_includes_every_file_and_its_subtitles(init_db, add_video)`: a video with `subtitles='[{"lang":"en","path":"A/2024/T [abcdefghijk].en.vtt","auto":false}]'` and both files written. Both appear under `media/`.
  - `test_a_file_that_vanished_is_skipped_and_not_listed(init_db, add_video)`: a ready row with no file in `all` mode. The archive has no `media/` member and the manifest's `media == []`.
  - `test_estimate_reports_each_mode(init_db, add_video)`: with the two videos above, `estimate(...)["unrecoverable"].videos == 1`, `["all"].videos == 2`, and `["all"].bytes > ["none"].bytes`.
  - `test_streaming_writes_a_valid_zip_to_an_unseekable_sink(init_db, add_video)`: join `stream_archive(...)` into bytes. `zipfile.ZipFile(...).testzip() is None`.
  - `test_cancelling_a_stream_removes_its_temp_snapshot(init_db, tmp_path)`: take one chunk from `stream_archive`, call `.close()` on the generator, then assert no `*.backup-snapshot*` file remains in `DATA_DIR`.
  - `test_zip64_member_over_4_gib(tmp_path)`: mark `@pytest.mark.slow` and skip when the filesystem has no sparse files. A 4.1 GiB sparse file written through the same member writer `write_archive` uses; `zipfile.ZipFile(...).getinfo(name).file_size == 4.1 GiB`.
  - `test_archive_name_per_mode`: `archive_name("none", datetime(2026,12,6,4,0,1))` gives `"horde-backup-20261206-040001.zip"`; for `"unrecoverable"` the suffix is `-videos.zip`, for `"all"` it is `-all-videos.zip`.
- [ ] **Step 2: Run** `pytest tests/test_backup_archive.py -v`. Expected: FAIL (`ModuleNotFoundError: app.services.backup.archive`).
- [ ] **Step 3: Move the nightly module** and fix the three imports. Run `pytest tests/test_backup.py -q`. Expected: PASS.
- [ ] **Step 4: Implement `archive.py`:**
  - The snapshot is `VACUUM INTO` a temp file `DATA_DIR/.backup-snapshot-<token>.db`, removed in `finally`.
  - Member writing:
    - use `ZipFile(out, "w")` on the unseekable stream;
    - write media with `zf.open(name, "w", force_zip64=True)` and `ZIP_STORED`, copying in 1 MiB blocks;
    - write the rest with `ZIP_DEFLATED`;
    - check `cancel` between blocks and raise `BackupCancelled` (an internal exception).
  - `stream_archive` adapts the writer to an iterator:
    - a worker thread writes into a `queue.Queue(maxsize=8)`-backed writable;
    - the generator yields chunks;
    - on `GeneratorExit` it sets `cancel` and joins the thread.
  - `horde_version` comes from `updates._baked_version()`, or `"dev"`. `schema_revision` comes from `stored_revision(engine)`.
  - Leave the `passphrase` parameter unused here: Task 3 wires it.
- [ ] **Step 5: Run** `pytest tests/test_backup_archive.py -v`. Expected: PASS.
- [ ] **Step 6: Commit:** `git commit -m "Write streaming backup archives in three video modes"`

### Task 3: Optional passphrase encryption

**Files:**
- Modify: `backend/requirements.txt` and `backend/requirements.lock` (add `cryptography`, regenerated with the repo's lock procedure; `scripts/check_requirements_lock.py` must pass), `THIRD-PARTY-NOTICES.md`
- Create: `backend/app/services/backup/crypto.py`
- Modify: `backend/app/services/backup/archive.py` (wrap the data part when `passphrase` is set)
- Test: `backend/tests/test_backup_crypto.py`

**Interfaces:**
- Produces, in `crypto.py`:
  - `class WrongPassphrase(ValueError)`
  - `@dataclass EncryptionInfo(kdf="scrypt", n=2**15, r=8, p=1, salt: str (b64), cipher="aes-256-gcm", chunk_size=1 << 20, nonce_prefix: str (b64, 4 bytes))`, with `to_dict()` and `from_dict()`
  - `new_info() -> EncryptionInfo`
  - `derive_key(passphrase: str, info: EncryptionInfo) -> bytes` (32 bytes)
  - `EncryptingWriter(out: BinaryIO, key: bytes, info: EncryptionInfo)`: a writable with `write()` and `close()`
  - `decrypt_to(src: BinaryIO, dest: BinaryIO, passphrase: str, info: EncryptionInfo) -> None`, which raises `WrongPassphrase` or `BackupInvalid`
- With a passphrase, `write_archive` writes `data.enc` (the encrypted inner zip of every data member) and sets `Manifest.encryption = info.to_dict()`.

- [ ] **Step 1: Write the failing tests:**
  - `test_round_trip`: 3.5 chunks of random bytes come back equal.
  - `test_exact_multiple_of_the_chunk_size_round_trips`: 2 full chunks round-trip.
  - `test_wrong_passphrase_raises_wrong_passphrase`.
  - `test_truncated_ciphertext_is_invalid_not_partial`:
    - drop the last record and expect `BackupInvalid`;
    - drop the last byte and expect `BackupInvalid`;
    - after a failure, `dest` has received no bytes beyond the records that verified (check that `decrypt_to` writes to `dest` only after each record verifies), and the caller deletes `dest`.
  - `test_reordered_or_flipped_records_are_invalid`: swapping records 0 and 1 raises `WrongPassphrase` (record 0 fails). Flipping a byte in record 2 raises `BackupInvalid`.
  - `test_encrypted_archive_hides_the_data_but_not_the_manifest(init_db, add_video)`: `write_archive(..., passphrase="pw")`:
    - the names are exactly `{"manifest.json", "data.enc"}`;
    - the manifest has `encryption.kdf == "scrypt"`;
    - the bytes `b"SQLite format 3"` do not appear anywhere in the archive.
- [ ] **Step 2: Run** `pytest tests/test_backup_crypto.py -v`. Expected: FAIL (import error).
- [ ] **Step 3: Implement the record format, exactly:**

```text
record i   = AESGCM(key).encrypt(nonce_i, plaintext_i, aad_i)      # ciphertext + 16-byte tag
nonce_i    = nonce_prefix (4 bytes) || i as 8-byte big-endian
aad_i      = b"horde-backup-v1" || i as 8-byte big-endian || final_flag (1 byte, 0 or 1)
writer     : emits full records of exactly chunk_size plaintext with final=0, then always
             one final record (final=1) holding the remainder, 0 <= len < chunk_size
             (an exact multiple ends with an empty final record)
reader     : reads chunk_size+16 bytes at a time; a short read is the final record
             (decrypt with final=1, then require EOF); a full record followed by EOF
             is truncation -> BackupInvalid; a failure on record 0 -> WrongPassphrase,
             on any later record -> BackupInvalid
```

  Use `hashlib.scrypt(passphrase.encode(), salt=..., n=..., r=..., p=..., maxmem=64 * 1024 * 1024, dklen=32)`.
- [ ] **Step 4: Wire `archive.py`:** with a passphrase, the data members go to an inner `ZipFile(EncryptingWriter(zf.open("data.enc", "w", force_zip64=True), ...), "w")`, and the media stay plain in the outer zip. Run `pytest tests/test_backup_crypto.py tests/test_backup_archive.py -v`. Expected: PASS.
- [ ] **Step 5: Check the lock:** `cd backend && python ../scripts/check_requirements_lock.py`. Expected: exit 0. The desktop runtime installs from the same `requirements.lock` (`desktop/scripts/build_runtime.py:154`), so it needs no separate change. `cryptography` has wheels for every desktop target.
- [ ] **Step 6: Commit:** `git commit -m "Encrypt the data part of a backup with an optional passphrase"`

### Task 4: Reading, validating and staging a restore

**Files:**
- Create: `backend/app/services/backup/restore.py`
- Test: `backend/tests/test_backup_restore_prepare.py`

**Interfaces:**
- Consumes: `Manifest`, `BackupInvalid`, `write_archive` (Task 2), `decrypt_to`, `WrongPassphrase`, `EncryptionInfo` (Task 3).
- Produces, in `restore.py`:
  - `RESTORE_DIR = "restore"` (under `DATA_DIR`)
  - `class BackupTooNew(ValueError)`, carrying `.revision`
  - `inspect(archive: Path) -> Manifest`
  - `@dataclass FoundBackup(path: Path, manifest: Manifest, size: int)`
  - `scan_folder(folder: Path) -> list[FoundBackup]`: newest first, only `*.zip` with a valid manifest, and it never writes.
  - `@dataclass Prepared(id: str, archive: Path, manifest: Manifest, counts: dict[str, int], media_found: int, media_missing: int, staged_dir: Path, delete_archive_after: bool)`
  - `prepare(archive: Path, passphrase: str | None, *, paths: Paths, delete_archive_after: bool) -> Prepared`. It writes `DATA_DIR/restore/prepared.json` and replaces any earlier prepared restore, deleting its staged directory.
  - `load_prepared(paths: Paths, prepared_id: str) -> Prepared | None`
  - `discard_prepared(paths: Paths) -> None`
- Staging: the data members go to `DATA_DIR/restore/staged-<id>/`, decrypted when needed. The passphrase is not stored anywhere after `prepare`. This is a refinement of the spec: the data part is decrypted while staging, and the media are never encrypted.

- [ ] **Step 1: Write the failing tests.** Build fixtures with `write_archive` into `tmp_path/b.zip`. For hostile cases, build zips by hand with `zipfile`:
  - `test_prepare_stages_the_data_and_counts_it(init_db, add_video)`:
    - `staged_dir/"horde.db"` exists;
    - `counts["videos"] == 1`;
    - `media_found == 0` and `media_missing == 0` in `none` mode.
  - `test_prepare_counts_media_found_in_a_mirror_beside_the_archive(init_db, add_video)`: a manifest with `media_in_archive=False` listing `imports/a.mp4`, with `tmp_path/media/imports/a.mp4` present. `media_found == 1`.
  - `test_encrypted_backup_needs_the_right_passphrase(init_db)`: `None` raises `WrongPassphrase`, `"bad"` raises `WrongPassphrase`, and `"pw"` gives a staged `horde.db`.
  - `test_hostile_archives_are_refused_before_anything_is_written` (parametrized), each raising `BackupInvalid`:
    - member names `../evil`, `/abs`, `media/../../evil`;
    - a symlink member (`external_attr` with `S_IFLNK << 16`);
    - a missing `manifest.json`;
    - `format: 99`;
    - a missing `horde.db`;
    - a `horde.db` that fails `PRAGMA quick_check` (random bytes after the header);
    - a database with `videos.file_path = "../../etc/passwd"`.
    After each case, `DATA_DIR/restore` holds no `staged-*` directory.
  - `test_a_newer_schema_is_refused(init_db)`: set `alembic_version` in the staged copy to `"9999_future"` and expect `BackupTooNew`. A database with no `alembic_version` table (pre-Alembic) is accepted.
  - `test_not_enough_space_is_refused(init_db, monkeypatch)`: patch `shutil.disk_usage` to report 1 byte free. Expect `BackupInvalid` with "space" in the message.
  - `test_scan_folder_lists_only_valid_backups_newest_first(tmp_path)`: two archives and a stray `notes.zip`. It returns the 2 archives, newest `created_at` first.
- [ ] **Step 2: Run** `pytest tests/test_backup_restore_prepare.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the checks in order:**
  1. Name safety over `infolist()`: no absolute names, no `..` parts, no symlink mode, and every name under the allowed top-level set.
  2. The manifest.
  3. Free space: the sum of `file_size` of the data members times 1.1 must fit on `DATA_DIR`.
  4. Extract or decrypt into the staged directory.
  5. Open the staged database read-only (`file:...?mode=ro`, `uri=True`): `quick_check`; `SELECT version_num FROM alembic_version`, which must be known to `ScriptDirectory.get_revision` or the table must be absent; then every `file_path` must resolve inside `paths.downloads`.
  6. Count the rows.
  7. Check the media against the archive members or the mirror.

  On any failure, `shutil.rmtree` the staged directory.
- [ ] **Step 4: Run** `pytest tests/test_backup_restore_prepare.py -v`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Validate and stage a backup for restore"`

### Task 5: Applying a restore at startup

**Files:**
- Modify: `backend/app/services/backup/restore.py` (`start`, `apply_pending`, `finish_pending`, `last_restore`, `request_restart`)
- Modify: `backend/app/main.py` (`lifespan`: call `apply_pending` right before `init_db(ctx.engine)` and `finish_pending` right after; both skipped when `ctx.e2e`)
- Test: `backend/tests/test_backup_restore_apply.py`

**Interfaces:**
- Consumes: `Prepared` and `load_prepared` (Task 4).
- Produces:
  - `start(paths: Paths, prepared: Prepared, *, requested_by: str) -> None`. It writes `DATA_DIR/restore/pending.json` as `{"prepared": ..., "phase": "staged"}`.
  - `request_restart() -> None`: `os.kill(os.getpid(), signal.SIGTERM)`. It is run from a `BackgroundTasks` hook so the response is sent first, and tests monkeypatch it.
  - `apply_pending(paths: Paths) -> None`. Phase `staged` → `swapped`. It moves the current state into `restore/previous/` and the staged files into place. On failure it rolls back, writes `last-restore.json` with `error`, and deletes `pending.json`.
  - `finish_pending(engine: Engine, paths: Paths) -> None`. Phase `swapped` → done. It runs the fix-ups, writes `last-restore.json` and deletes `pending.json`.
  - `@dataclass LastRestore(at: datetime, backup_created_at: datetime, horde_version: str, counts: dict[str,int], missing: int, media_pending: int, error: str | None, answered: bool)`
  - `last_restore(paths) -> LastRestore | None`
  - `mark_answered(paths) -> None`
  - `prune_previous(paths: Paths, now: datetime) -> bool`
  - `finish_pending` also writes `DATA_DIR/restore/pending-media.json` (`{archive, media_in_archive, entries, delete_archive_after}`) when the manifest lists media, for Task 6.
- Moved aside and replaced: `horde.db`, `horde.db-wal`, `horde.db-shm`, `app_settings.json`, `app_settings.json.bak`, `secret_key`, `avatars/`, `fonts/`, `backgrounds/`, `thumbnails/`. The sprites directory is cleared.

- [ ] **Step 1: Write the failing tests.** Each simulates a restart: make a backup on install A, build a fresh `tmp_dirs`-style install B with a different `DATA_DIR`, then call `prepare`, `start`, `apply_pending(B)`, `init_db(B.engine)` and `finish_pending(B.engine, B)`:
  - `test_restore_brings_back_accounts_settings_history_and_playlists`:
    - A has an admin `alice` (password `pw-alice-123`), a playlist with the video, `UserVideoState` at 42 s, and a non-default `progress_expiry_days=30`;
    - after the restore, B has `alice` and `accounts.verify_password` passes;
    - B has the playlist, the 42 s state and `progress_expiry_days == 30`.
  - `test_sessions_and_unfinished_downloads_are_dropped`: A has a session row and a queued `DownloadJob` plus a finished one. In B, `user_sessions` is empty and only the finished job remains.
  - `test_videos_without_files_become_missing_and_files_present_stay_ready`: of two videos, only one file exists in B's downloads. Their statuses are `missing` and `ready`.
  - `test_thumbnail_paths_are_rewritten_to_this_data_dir` (Review Focus 1):
    - A's row has `thumbnail_path=str(A_data/"thumbnails"/"1.jpg")`; in B it equals `str(B_data/"thumbnails"/"1.jpg")` and the file exists;
    - a Windows-style stored path `C:\\Users\\x\\Horde\\data\\thumbnails\\1.jpg` also maps to B by basename;
    - `sprite_path` is `None`.
  - `test_trash_entries_without_a_folder_are_dropped`.
  - `test_restore_over_existing_media_keeps_unknown_files` (Review Focus 4): B's downloads already hold `Other/x.mp4`, which A doesn't know. After the restore the file still exists, and a scanner pass adds it with `needs_review=True`.
  - `test_a_failed_swap_rolls_back_and_reports`: monkeypatch the move of `secret_key` to raise `OSError`. B's original `horde.db` bytes are back, `last_restore(B).error` is set and `pending.json` is gone.
  - `test_finish_is_resumable_after_a_crash`: run `apply_pending` only (phase `swapped`), then call `finish_pending` twice. The second call is a no-op.
  - `test_previous_state_is_kept_then_pruned_after_7_days`: `prune_previous(paths, now)` removes `restore/previous/` only when `last-restore.json.at` is more than 7 days old.
  - `test_lifespan_applies_a_pending_restore_before_init_db(monkeypatch, ...)`: start the test app's lifespan with a staged `pending.json` and assert that `apply_pending` was called before `init_db` (record the order with monkeypatched spies).
- [ ] **Step 2: Run** `pytest tests/test_backup_restore_apply.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** The fix-ups use the models at head inside one transaction:
  - Rewrite `thumbnail_path`: if it starts with `manifest.data_dir`, swap that prefix for `paths.data`; else use `paths.thumbnails / PureWindowsPath(p).name if "\\" in p else PurePosixPath(p).name`. Keep it only if the file exists, else `None`.
  - Set `sprite_path = None`.
  - Rewrite any other absolute `DATA_DIR` path column the same way. Find them with `grep -n "_path" app/models.py` and handle each one that stores an absolute path (playlist covers, channel avatars).
  - `DELETE FROM user_sessions`.
  - Delete `download_jobs` whose status is not finished.
  - Delete `trash_entries` whose folder is missing.
  - `UPDATE videos SET status='missing'` where the file does not exist.
  - `prune_previous` is called by the scheduled worker (Task 7).
- [ ] **Step 4: Run** `pytest tests/test_backup_restore_apply.py -v`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Apply a staged restore at startup and mark videos not on disk"`

### Task 6: Copying video files back after a restore

**Files:**
- Create: `backend/app/services/backup/media_restore.py`
- Modify: `backend/app/main.py:_start_workers` (start it), `backend/app/context.py`. Add `BackupState` on `AppContext` as `ctx.backup`, with `lock: threading.Lock`, `running: str | None`, `last: BackupRunResult | None`, `media_progress: MediaRestoreProgress | None` and `download_tokens: dict[str, DownloadToken]`. Create `services/backup/state.py` with `BackupState`, `BackupRunResult(at: datetime, ok: bool, path: str | None, size: int | None, error: str | None)` and `DownloadToken(created: float, media: MediaMode, passphrase: str | None)`.
- Test: `backend/tests/test_backup_media_restore.py`

**Interfaces:**
- Consumes: `LastRestore`, `last_restore` and `pending-media.json` (Task 5).
- Produces:
  - `@dataclass MediaRestoreProgress(total: int, done: int, failed: int, current: str | None)`
  - `create_worker(ctx: AppContext) -> BackgroundWorker | None` (registry name `backup-media-restore`; `None` when nothing is pending)
  - `run_media_restore(paths: Paths, engine: Engine, progress: MediaRestoreProgress, stop: threading.Event) -> None`

- [ ] **Step 1: Write the failing tests:**
  - `test_files_from_the_archive_land_and_their_rows_turn_ready`: an `all`-mode backup of one video, restored as in Task 5 into an install without the file. After `run_media_restore`, the file exists with identical bytes, the row is `ready`, `pending-media.json` is gone and the progress is `done == 1`.
  - `test_files_come_from_the_mirror_for_a_scheduled_backup`: the same, with `media_in_archive=False` and `media/` beside the archive.
  - `test_an_uploaded_archive_is_deleted_after_its_media_are_copied`: `delete_archive_after=True`.
  - `test_stopping_part_way_resumes_without_recopying`: set `stop` after the first file. A second run copies only the rest (check the first file's mtime is unchanged).
  - `test_an_existing_identical_file_is_not_overwritten`.
- [ ] **Step 2: Run** `pytest tests/test_backup_media_restore.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** Copy to `<dest>.restore-part`, then `os.replace`. Show the job in Background activity with `activity.start("restore_media", "Restoring video files", total=n)`, `activity.update(task_id, done=i)` and `activity.finish`. Add the kind to `KIND_GROUPS` as `library`. Re-check each destination path resolves inside `paths.downloads`. After each video's files, set its row `ready` in a short transaction. Record progress after each file so a restart resumes.
- [ ] **Step 4: Run** `pytest tests/test_backup_media_restore.py -v`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Copy a backup's video files back in the background"`

### Task 7: Scheduled backups and the media mirror

**Files:**
- Create: `backend/app/services/backup/schedule.py`, `backend/app/services/backup/mirror.py`
- Delete: `backend/app/services/backup/nightly.py`. Replace `tests/test_backup.py` with `tests/test_backup_schedule.py`: the nightly behaviour is intentionally replaced, and the tests that still apply (consistent copy, worker stops promptly, failure backs off, lifespan registers it) move over.
- Modify: `backend/app/services/app_settings.py` (`DEFAULTS["backup"]`, normalize), `backend/app/services/metrics.py:171` (newest scheduled archive), `backend/app/services/notifications/events.py` and `render.py` (the `BACKUP_FAILED = "backup_failed"` event), `backend/app/main.py:236` (start the new worker)
- Docs, in this task: `docs/ops/environment.md` (the env vars now seed the defaults), `docs/ops/notifications.md` (a "Backup failed" row, on for new targets), `.env.example`
- Test: `backend/tests/test_backup_schedule.py`

**Interfaces:**
- Consumes: `write_archive`, `archive_name` and `select_media` (Task 2), `prune_previous` (Task 5), and `ctx.backup: BackupState` and `BackupRunResult` (Task 6, `services/backup/state.py`).
- Produces:
  - `@dataclass BackupSettings(enabled: bool, dir: str, frequency: Literal["daily","weekly"], hour: int, keep: int, media: MediaMode, passphrase: str)`
  - `load_settings(paths: Paths) -> BackupSettings`
  - `save_settings(paths: Paths, update: BackupSettings) -> BackupSettings`, which raises `BackupDirError` (with a reason) when the directory is not writable
  - `run_backup(ctx: AppContext, *, reason: Literal["scheduled","manual"]) -> BackupRunResult`, which raises `BackupBusy` when `ctx.backup.lock` is held
  - `backup_due(settings, last_ok: datetime | None, now: datetime) -> bool`
  - `create_worker(ctx: AppContext) -> BackgroundWorker`, registry name `nightly-backup`
  - `sync_mirror(folder: Path, entries: list[MediaEntry], downloads: Path, stop) -> None`
  - `prune(folder: Path, keep: int) -> list[Path]`, which also deletes mirror files no kept manifest lists

- [ ] **Step 1: Write the failing tests:**
  - `test_defaults_come_from_the_environment(monkeypatch, init_db)`: `HORDE_BACKUP_HOUR=2` and `HORDE_BACKUP_KEEP=3` give `hour == 2`, `keep == 3`, `dir == str(DATA_DIR/"backups")`, `media == "none"`, `passphrase == ""`.
  - `test_due_daily_and_weekly`:
    - daily with `hour=4`: last success yesterday and now 03:59 → `False`; now 04:00 → `True`; last success today → `False`;
    - weekly: last success 6 days ago → `False`; 7 days ago, past the hour → `True`;
    - never run, past the hour → `True`.
  - `test_a_run_writes_an_archive_and_prunes_to_keep(init_db, add_video)`: with `keep=2`, three runs at different clocks leave exactly 2 `horde-backup-*.zip`, no `.part`, and old `horde-nightly-*.db` files untouched.
  - `test_a_failed_run_leaves_no_part_and_notifies(init_db, monkeypatch)` (Review Focus 3): make `write_archive` raise after writing some bytes. No `*.part` remains, `result.ok is False`, and `ctx.notifier.emit` was called with `"backup_failed"`.
  - `test_mirror_copies_only_changed_files_and_prunes_by_reference(tmp_path)`:
    - the first sync copies 2 files;
    - a second sync with one changed size copies 1;
    - after `prune` with `keep=1`, where the newest manifest lists only one file, the other mirror file is gone;
    - with `keep=2`, where an older kept manifest still lists it, it stays.
  - `test_unwritable_dir_is_refused_with_a_reason(init_db, tmp_path)`: a read-only directory raises `BackupDirError`.
  - `test_busy_lock_refuses_a_second_run(init_db)`.
  - `test_encrypted_scheduled_backup_uses_the_saved_passphrase(init_db)`: with `passphrase="pw"`, the archive's manifest has `encryption` set.
  - `test_metrics_report_the_newest_scheduled_archive(init_db)`.
  - `test_the_worker_stops_promptly` and `test_failure_backs_off_an_hour`, ported from `tests/test_backup.py` to the new worker.
  - `test_lifespan_registers_the_backup_worker_unless_disabled`, ported.
- [ ] **Step 2: Run** `pytest tests/test_backup_schedule.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement:**
  - Store the settings under `app_settings["backup"]` as a dict. `AppSettingsRead` must not gain it, so the general settings API never exposes the passphrase.
  - The worker loop is the same shape as the old one (startup delay of 120 s, 60 s checks, a 3600 s retry after failure). It also calls `prune_previous` once a day.
  - A scheduled run writes `name + ".part"` in `dir`, then `os.replace`. For video modes it first calls `sync_mirror` and passes `media_in_archive=False`.
  - Each run shows in Background activity as `activity.start("backup", "Backing up")`.
- [ ] **Step 4: Run** `pytest tests/test_backup_schedule.py tests/test_notifications*.py -q`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Replace nightly database copies with scheduled backups"`

### Task 8: The restore report and queuing downloads again

**Files:**
- Create: `backend/app/services/backup/report.py`
- Modify: `backend/app/api/videos.py:redownload_video` (extract the job construction into `services/backup/report.py:new_replace_job` and call it from both places)
- Test: `backend/tests/test_backup_report.py`

**Interfaces:**
- Consumes: `VideoStatus.missing` and `effective_source_url` (Task 1).
- Produces:
  - `Reason = Literal["unrecoverable", "not_queued", "downloading", "failed"]`
  - `@dataclass ReportItem(video_id: int, title: str, channel: str | None, reason: Reason, error: str | None, error_kind: str | None, size: int | None)`
  - `report(session, *, reason: Reason | None, page: PageRequest) -> tuple[list[ReportItem], str | None]`
  - `report_counts(session) -> dict[Reason, int]`
  - `new_replace_job(video: Video, *, quality_preset: str, normalize_volume: bool, video_codec: str) -> DownloadJob`
  - `preset_for_height(height_px: int | None) -> str`
  - `queue_missing(session, *, only_failed: bool) -> int`

- [ ] **Step 1: Write the failing tests:**
  - `test_each_missing_video_gets_one_reason(session, add_video)`: four missing videos:
    - an import → `unrecoverable`;
    - a YouTube video with no job → `not_queued`;
    - one with a queued replace job → `downloading`;
    - one with a failed replace job (`error="Video unavailable"`, `error_kind="unavailable"`) → `failed` with that error;
    - `report_counts` gives `{unrecoverable:1, not_queued:1, downloading:1, failed:1}`.
  - `test_queue_all_skips_active_and_unrecoverable(session, add_video)` (Review Focus 5): it returns `1` and creates one `DownloadJob` for the `not_queued` video. Calling it again returns `0`.
  - `test_retry_failed_queues_only_failed(session, add_video)`.
  - `test_queue_all_handles_thousands_in_one_call(session)`: insert 3,000 missing rows with `executemany`. `queue_missing` returns 3000 in under 10 s and issues one `enqueue_download` call per job, with no extractor network calls (`monkeypatch` the extractor so it raises).
  - `test_preset_for_height`: `None` → the default preset, `1080` → `"1080p"`, `1440` → `"1440p"`, `700` → `"720p"`. Use the closest preset name that exists in `services/downloads` presets, never higher than the old height.
  - `test_redownload_route_uses_the_shared_job_builder(client, add_video)`: `POST /api/videos/{id}/redownload` still creates the same job fields as before (`title_override`, `channel_override`, `replace_video_id`).
- [ ] **Step 2: Run** `pytest tests/test_backup_report.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** The report query is `status = missing` videos left-joined to their newest `download_jobs` row by `replace_video_id` (`max(id)`). Paginate with `services/pagination.offset_cursor`.
- [ ] **Step 4: Run** `pytest tests/test_backup_report.py tests/test_api_videos*.py -q`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Report videos that did not come back and queue them again"`

### Task 9: The backup API

**Files:**
- Create: `backend/app/api/backup.py` (`router = APIRouter(prefix="/api/backup", tags=["backup"])`), registered in `app/main.py`'s router tuple
- Modify: `backend/app/schemas.py` (request and response models below), `backend/app/auth.py:PUBLIC_ROUTES` (the four first-run routes), `backend/app/security.py:_UPLOAD_LIMITS` (two upload routes capped by `uploads.max_video_upload_bytes`), `backend/tests/test_permissions.py` (`GATES`), `backend/openapi.json`
- Test: `backend/tests/test_api_backup.py`

**Interfaces:**
- Consumes: everything above.
- Schemas: `BackupEstimateRead{none, unrecoverable, all: ModeEstimateRead{bytes, videos}}`, `BackupSettingsRead{enabled, dir, frequency, hour, keep, media, passphrase_set: bool, dir_inside_data: bool}`, `BackupSettingsUpdate{... passphrase: str | None (None keeps it, "" clears it)}`, `BackupStatusRead{running: str | None, last: BackupRunRead | None, media_restore: MediaRestoreRead | None}`, `DownloadTokenRequest{media, passphrase: str | None}`, `DownloadTokenRead{url: str}`, `RestoreScanRequest{folder: str}`, `FoundBackupRead{path, created_at, horde_version, mode, encrypted: bool, size, counts}`, `RestorePrepareRequest{path: str | None, passphrase: str | None}` (the upload route takes a multipart file plus a form passphrase), `PreparedRead{id, created_at, horde_version, mode, counts, media_found, media_missing, size}`, `RestoreStartRequest{id: str}`, `LastRestoreRead`, `RestoreReportPage{items: list[ReportItemRead], next_cursor, counts}`, `RestoreQueueRequest{only_failed: bool}`, `RestoreQueueRead{queued: int}`.
- Routes:

| Method and path | Gate | Notes |
|---|---|---|
| `GET /api/backup/estimate` | admin | |
| `POST /api/backup/download-token` | admin + recent auth | 60 s single-use token on `ctx.backup.download_tokens` |
| `GET /api/backup/download/{token}` | admin | `StreamingResponse(stream_archive(...), media_type="application/zip")`, `Content-Disposition: attachment; filename=<archive_name>` |
| `GET /api/backup/settings` / `PUT` | admin / admin + recent auth | |
| `POST /api/backup/run` | admin | 409 `backup_running` |
| `GET /api/backup/status` | admin | |
| `POST /api/backup/restore/upload` | admin | streams with `uploads.save_upload` to `DOWNLOADS_DIR/.horde-staging/restore/<id>.zip`, then `prepare(..., delete_archive_after=True)` |
| `POST /api/backup/restore/scan` | admin | |
| `POST /api/backup/restore/prepare` | admin | from a folder path |
| `POST /api/backup/restore/start` | admin + recent auth | `start()`, then `BackgroundTasks.add_task(request_restart)`, then 202 |
| `POST /api/backup/first-run/upload`, `/scan`, `/prepare`, `/start` | public while `accounts.count_users(session) == 0`, else 403 `restore_not_allowed` | same bodies |
| `GET /api/backup/restore/last` | admin | |
| `POST /api/backup/restore/dismiss` | admin | `mark_answered` |
| `GET /api/backup/restore/report?reason=&cursor=` | admin | |
| `POST /api/backup/restore/queue` | admin | |

- Error codes:
  - `backup_running` 409;
  - `backup_invalid` 400;
  - `backup_too_new` 409 (with `extra.revision`);
  - `backup_wrong_passphrase` 400;
  - `restore_not_allowed` 403;
  - `not_enough_space` 507;
  - `backup_dir_invalid` 400;
  - `download_token_invalid` 404.

- [ ] **Step 1: Write the failing tests** in `tests/test_api_backup.py`:
  - `test_member_gets_403_on_every_backup_route(member_client)`: this is also covered by the `GATES` introspection.
  - `test_download_token_then_download_streams_a_zip(client, add_video)`:
    - `POST` the token request with `{"media":"none"}` and get a `url`;
    - `GET url` returns 200, `content-type` `application/zip`, a filename matching `horde-backup-\d{8}-\d{6}\.zip`, and a body that parses as a zip;
    - a second `GET` returns 404 `download_token_invalid`.
  - `test_download_token_needs_recent_auth(stale)` gives 403 `reauth_required`. The same holds for `PUT /api/backup/settings` and `POST /api/backup/restore/start`. Reuse the `stale` fixture pattern from `tests/test_auth_hardening.py`.
  - `test_passphrase_never_comes_back(client)`: `PUT` settings with a passphrase, then `GET` shows `passphrase_set: true`, and the response body text does not contain the passphrase. The same holds for `GET /api/settings`.
  - `test_first_run_routes_work_only_without_accounts(anon_client, init_db)`: with an admin present, `POST /api/backup/first-run/scan` gives 403 `restore_not_allowed`. After deleting all users, `scan` of an empty folder returns 200 `[]`.
  - `test_restore_flow_through_the_api(client, tmp_path, monkeypatch)`:
    - `upload` a backup, `start` with the returned id, and get 202;
    - `request_restart` (monkeypatched) was called once;
    - `pending.json` exists.
  - `test_wrong_passphrase_and_too_new_map_to_their_codes(client)`.
  - `test_report_and_queue_routes(client, add_video)`.
  - `test_run_while_running_is_409(client)`.
- [ ] **Step 2: Run** `pytest tests/test_api_backup.py tests/test_permissions.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the router, schemas, gates and limits. Then regenerate `openapi.json` with the command from Global Constraints.
- [ ] **Step 4: Run** `pytest tests/test_api_backup.py tests/test_permissions.py tests/test_openapi*.py -q && mypy app`. Expected: PASS, with zero mypy errors.
- [ ] **Step 5: Check the desktop shell.** Read `desktop/src/main.ts` (`recover()`, the exit handler in `server.ts`). A restore exit must be followed by a restart with no "stopped working" dialog. One exit fits within `RestartLimiter(3, 5 min)`. If a crash notice is shown for this exit, have `request_restart` write `DATA_DIR/restore/restarting` and teach the shell's exit handler to treat that marker as intentional and restart quietly, with a desktop vitest case.
- [ ] **Step 6: Commit:** `git commit -m "Add the backup and restore API"`

### Task 10: Settings → System → Backup

**Files:**
- Create: `frontend/src/api/backup.ts` (wire it into `frontend/src/api.ts`), `frontend/src/queries/backup.ts` (TanStack hooks plus keys), `frontend/src/pages/settings/system/BackupSection.tsx`, `CreateBackupDialog.tsx`, `AutomaticBackups.tsx`, `RestorePanel.tsx` (shared with the first-run screen; takes `firstRun: boolean`), `LastRestoreReport.tsx`, `frontend/src/pages/settings/system/backupFormat.ts` plus `backupFormat.test.ts`
- Modify: `frontend/src/pages/settings/SystemTab.tsx` (render `<BackupSection />` after `StorageSection` under `Section anchor="backup" title="Backup"` with the search keywords `backup`, `restore`, `export`), `frontend/src/api/schema.d.ts` (`npm run gen:api`)
- Test: `frontend/src/pages/settings/system/backupFormat.test.ts` (vitest)

**Interfaces:**
- Consumes: the API from Task 9 (types from `schema.d.ts`).
- Produces:
  - `RestorePanel({ firstRun }: { firstRun: boolean })`, used by Task 11;
  - `useLastRestore()`, `useRestoreQueue()` and `useRestoreReport(reason)` in `queries/backup.ts`;
  - `formatModeLabel(mode)`, `describeEstimate(est: ModeEstimate): string` and `restoreReasonLabel(reason, error?)` in `backupFormat.ts`.

- [ ] **Step 1: Write the failing vitest cases** in `backupFormat.test.ts`:
  - `describeEstimate({bytes: 45_000_000, videos: 0})` gives `"About 45 MB"`;
  - `describeEstimate({bytes: 3.2e12, videos: 4210})` gives `"About 3.2 TB (4,210 videos)"`;
  - `restoreReasonLabel("unrecoverable")` gives `"Can't be downloaded again: imported file, not in the backup"`;
  - `restoreReasonLabel("failed", "Video unavailable")` gives `"Download failed: Video unavailable"`;
  - `formatModeLabel("unrecoverable")` gives `"Only videos that can't be downloaded again"`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/pages/settings/system/backupFormat.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement the components:**
  - **CreateBackupDialog**:
    - three radio options with `describeEstimate`;
    - the "All videos" option shows the warning "This copies every video file into the backup: about {size}. Most backups don't need this.";
    - the **Protect with a passphrase** checkbox reveals two fields and the warning "Without this passphrase the backup can't be restored. Horde can't recover it.", and the Download button stays disabled until both fields match;
    - Download calls the token route, then sets `window.location.href = url`.
  - **AutomaticBackups**: a form bound to the settings, a folder field with the server's `backup_dir_invalid` reason shown inline, a `dir_inside_data` hint ("This folder is on the same disk as Horde's data. Pick another disk or a network share so a disk failure doesn't take both."), the last result, and **Back up now**.
  - **RestorePanel**:
    - choose **Upload a backup** or **From a folder on the server** (scan, then a list);
    - a passphrase prompt when `encrypted`;
    - a preview card;
    - a confirm, which in Settings asks for `RESTORE` typed, and on the first-run screen is a plain button;
    - after `start`, a "Restoring, Horde is restarting…" state that polls `/api/ping` every 2 s, reloads when it answers with a new boot, and after 120 s shows "Start Horde again to finish the restore."
  - **LastRestoreReport**: counts by reason, a paginated list with reason labels, **Queue all**, **Retry failed**, **Show in library** (`/?missing=1`), **Remove from library** (bulk delete through the existing delete route, with `ConfirmDialog`).
  - Follow `DESIGN.md` tokens and give every input a label.
- [ ] **Step 4: Run** `npx vitest run src/pages/settings/system && npm run lint && npm run typecheck`. Expected: PASS, with no warnings.
- [ ] **Step 5: Commit:** `git commit -m "Add the Backup section to Settings"`

### Task 11: First-run restore, the Restore finished dialog, and "Not on disk" in the library

**Files:**
- Modify: `frontend/src/pages/CreateAdmin.tsx` (a secondary link "Moving from another Horde? Restore from a backup" that toggles `<RestorePanel firstRun />`)
- Create: `frontend/src/components/RestoreFinishedDialog.tsx`. Mount it in the app shell for admins when `useLastRestore().data && !answered`. Its copy: "Restore finished", the counts, and "{n} videos can be downloaded again (about {size}). Queue them all?" with **Queue all** and **Not now**; both dismiss.
- Modify: `frontend/src/pages/library/libraryQuery.ts` (`LibraryParams.missing: boolean` from `params.get("missing") === "1"`) and its test, `frontend/src/queries/videos.ts` (pass `missing`), `frontend/src/pages/library/LibraryHeader.tsx` (a removable "Not on disk" chip while the filter is active), `frontend/src/components/VideoCard.tsx` (for `status === "missing"`: muted thumbnail `opacity-50 grayscale` plus a "Not on disk" badge), `frontend/src/pages/Watch.tsx` (for a missing video: no player, a panel "This video's file isn't on this server." with **Download again** for `can("download")` when it has a source, else "It can't be downloaded again: it was imported, and the file wasn't in the backup.")
- Test: `frontend/src/pages/library/libraryQuery.test.ts`

**Interfaces:**
- Consumes: `RestorePanel`, `useLastRestore` and `useRestoreQueue` (Task 10); `GET /api/videos?missing=true` (Task 1); `VideoRead.status` including `"missing"`; `VideoRead.source_url`.

- [ ] **Step 1: Write the failing vitest case:** `readLibraryParams(new URLSearchParams("missing=1")).missing === true`, and an empty query gives `false`.
- [ ] **Step 2: Run** `npx vitest run src/pages/library/libraryQuery.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** the changes listed under Files.
- [ ] **Step 4: Run** `npx vitest run && npm run lint && npm run typecheck`. Expected: PASS.
- [ ] **Step 5: Commit:** `git commit -m "Show not-on-disk videos and offer restore on first run"`

### Task 12: Browser tests

**Files:**
- Modify: `backend/app/e2e_seed.py`:
  - in `app` mode, seed one `VideoStatus.missing` YouTube video titled `"Restored talk"`, one missing import titled `"Home movie"`, and `DATA_DIR/restore/last-restore.json` with `answered: false`;
  - do not seed it in the mode the other specs use for the dialog-free library, so it doesn't cover them: add a dedicated `HORDE_E2E_MODE=restore` if the seeded dialog would block existing specs. Check by running one existing library spec.
- Create: `frontend/e2e/backup.spec.ts`

- [ ] **Step 1: Write the specs:**
  - `"creating a backup downloads a zip"`: Settings → System → Backup → **Create backup** → **No videos** → Download. The `page.waitForEvent("download")` filename matches `/^horde-backup-\d{8}-\d{6}\.zip$/`.
  - `"the all-videos option warns about size"`: picking **All videos** shows text containing "copies every video file".
  - `"the passphrase must be typed twice"`: Download stays disabled while the fields differ.
  - `"restore finished offers to queue the downloads"`: the dialog shows "Restore finished", and **Queue all** closes it and shows a toast or the queued count.
  - `"not on disk videos are marked and filterable"`: the `/?missing=1` grid shows "Restored talk" and "Home movie", each with a "Not on disk" badge. Removing the chip shows the whole library.
  - `"a missing import explains why it can't come back"`: opening "Home movie" shows "can't be downloaded again" and no player.
- [ ] **Step 2: Build and run:** `cd frontend && npm run build && npx playwright test e2e/backup.spec.ts --config playwright.local.config.ts --trace off`. Expected: all pass. Then run `npx playwright test e2e/library.spec.ts e2e/watch.spec.ts --config playwright.local.config.ts --trace off` and expect it to stay green.
- [ ] **Step 3: Commit:** `git commit -m "Cover backup, restore and not-on-disk videos in browser tests"`

### Task 13: Docs, ADR and the full gate

**Files:**
- Modify:
  - `docs/ops/backup-restore.md`: rewrite around the feature, keeping volume snapshots as an alternative, and keep the `{ #nightly }` anchor as a "Scheduled backups" heading so old links work;
  - `docs/settings/system.md`: replace the "Backup" section;
  - `docs/ops/storage-layout.md`: `data/restore/`, `.horde-staging/restore/` and `backups/` with `media/`;
  - `docs/features.md`;
  - `docs/guides/library.md`: "Not on disk";
  - `docs/getting-started/first-run.md`: "Restore from a backup";
  - `README.md` if it mentions backups;
  - `CHANGELOG.md` (Unreleased).
- Create: `docs/adr/0040-backups-are-snapshots-restored-at-startup.md` (Context / Decision / Consequences; use the next free number), listed in `docs/adr/index.md` and `mkdocs.yml`
- Modify: `docs/superpowers/specs/2026-12-06-library-backup-design.md` status line → "approved, implemented", and add one line noting the passphrase refinement from Task 4.

- [ ] **Step 1: Write the docs above.**
- [ ] **Step 2: Run** `mkdocs build --strict`. Expected: exit 0.
- [ ] **Step 3: Run the full gate:** `PYTHON=$SCRATCH/venv314/bin/python PATH=$SCRATCH/venv314/bin:$PATH scripts/check.sh --e2e`, with `E2E_SHARDS=4` and the local Playwright config per Global Constraints. Expected: every stage green.
- [ ] **Step 4: Commit:** `git commit -m "Document backups and restore"`
- [ ] **Step 5: Independent review.** Use a fresh reviewer agent on the most capable model, prompted with "assume it is broken, prove each part works". It covers the whole branch diff against `main`, with emphasis on the Security section of the spec and the five Review Focus items. Fix the findings in their own commits, then re-run the affected tests and the gate.
- [ ] **Step 6: Push:** `git push -u origin claude/awesome-lamport-pmztot`.
