# Backup & restore

A Horde backup is one `.zip` file holding everything needed to set up another Horde exactly as before: the accounts and their passwords, the settings, playlists, subscriptions, watch history, notes, tags and the list of videos. It can also hold the video files. Restore it on a new install (or the same one) and the library comes back, ready to download its videos again.

Everything here is in **Settings → System → Backup** (administrators only).

!!! warning "Treat a backup like a password"
    A backup holds every account's password hash and two-factor secret, the key that signs media links, and the API keys in the settings. Keep it somewhere private, or protect it with a [passphrase](#passphrase). Horde writes scheduled backups readable by its own user only, where the folder allows it (a network share may not).

!!! warning "In-app reset is not a volume wipe"
    **Settings → System → Reset Horde** restores `app_settings.json` to defaults and re-runs the setup wizard. With **Erase all media**, it deletes library files *inside* the mounted downloads directory and related DB rows. It does **not** change Compose host paths, cookie files, or env API keys. To throw away an entire dataset, snapshot/delete the host `DATA_PATH` and `DOWNLOADS_PATH` volumes instead.

## What a backup holds

| In every backup | Only when you include videos |
|-----------------|------------------------------|
| The database (`horde.db`: accounts, library, playlists, subscriptions, history, notes, tags, AI data), copied consistently while Horde runs | Video files, each with its subtitle files |
| `app_settings.json` and `secret_key` | |
| Thumbnails, profile pictures, uploaded fonts and backgrounds, and the test set and reports of [Compare models](../settings/ai.md) | |

Left out because Horde makes them again: seek-preview sprites, H.264 copies, the channel feed cache, the server log, update files and the trash.

There are three choices for the videos. **Create backup…** shows how big each one would be before you pick:

| Videos | What it is for |
|--------|----------------|
| **No videos** (default) | A small backup, usually megabytes. A restore lists the videos and offers to download them again. Imports and uploads have no link to download them from, so this choice leaves them out for good: the page says how many that are. |
| **Only videos that can't be downloaded again** | Adds the files of videos with no link to download them from: imports and uploads. Everything else is downloaded again after a restore. |
| **All videos** | Adds every video file. The backup becomes about as large as the library. |

The file is named `horde-backup-YYYYMMDD-HHMMSS.zip`, with `-videos` or `-all-videos` before `.zip` in the video modes. It is an ordinary zip: any zip tool can list it, and `manifest.json` inside says when and by which Horde version it was made, what it counts and which video files it carries.

## Create a backup

**Settings → System → Backup → Create backup…**: choose the videos, optionally a [passphrase](#passphrase), then **Download**. The browser downloads the backup as Horde writes it, so even an all-videos backup needs no extra disk space on the server.

## Scheduled backups { #nightly }

**Automatic backups** writes a backup to a folder Horde can see, on a schedule:

| Setting | Meaning |
|---------|---------|
| **Back up automatically** | On or off. |
| **Folder** | Where backups go: a local folder, another disk, or a network share mounted into the container (Horde does not mount shares itself). Horde checks it can write there before saving. Inside Horde's data folder only its `backups` folder (the default) or a folder in it is allowed, and the page suggests another disk: a disk failure would take both. |
| **How often** | **Daily**, or **Weekly**: 7 days after the last backup that worked. |
| **At (server time)** | The hour after which a due backup runs. If Horde was off then, it runs once it is back. |
| **Backups to keep** | Older backups in the folder are deleted after each one that works, except one a restore is still copying video files back from. |
| **Videos** | The same three choices as a download. |
| **Protect with a passphrase** | See [Passphrase](#passphrase). |

**Back up now** runs one at once (save your changes first). One backup runs at a time. The page shows the last result: when, where, how big, or why it failed. A failed backup sends the **Backup failed** [notification](notifications.md) and is tried again an hour later.

Until an administrator saves this section, its defaults come from `HORDE_BACKUP_ENABLED`, `HORDE_BACKUP_HOUR` and `HORDE_BACKUP_KEEP` ([Environment variables](environment.md)): daily at 4:00, keeping 7, in `DATA_DIR/backups`, without videos.

**Video files in scheduled backups.** Copying the whole library into every backup would rewrite it every day. Instead, a scheduled backup with videos keeps the files in a `media/` folder beside the backups and copies only files that are new or changed since the last run. Each backup's manifest lists the files it needs; a file in `media/` is deleted only when no kept backup lists it, a restore is not still copying it back, and it is not the file of a video shown "Not on disk" (which may be its only copy), so restoring any kept backup finds its files. Keep the `media/` folder with the backups when you move them. Horde marks the `media/` folder it makes (`.horde-backup-mirror`) and only ever writes to or deletes from that one: it refuses a backup folder whose `media/` folder already holds other files, or holds the library or Horde's data folder, and checks the folder again before each run.

??? note "The old nightly database copies"
    Before this, Horde copied only the database each night, to `DATA_DIR/backups/horde-nightly-YYYYMMDD.db`. Scheduled backups replace that copy. Old `horde-nightly-*.db` files are no longer deleted by Horde, and you can delete them yourself.

    Horde still writes `DATA_DIR/backups/horde-pre-*.db` before it migrates the database to a newer schema or repairs rows an older version left behind (the newest five are kept), and `app_settings.json.bak` beside the settings file. `update.sh` takes its own verified database backup before every update (see [Updating](../getting-started/updating.md#backups)).

## Passphrase { #passphrase }

A passphrase is off by default. With one, the database, settings, secret key and uploads are encrypted inside the backup (`data.enc`: the key comes from the passphrase through scrypt, and the data is encrypted with AES-256-GCM in chunks, so a damaged, cut short or tampered file is refused rather than restored in part). What stays readable:

- `manifest.json`, so a backup can be previewed and scheduled backups pruned without the passphrase. It holds dates, versions, counts and the list of video files, and nothing secret.
- The video files. They hold no secrets, and encrypting them would make every backup with videos slow.

You type the passphrase twice when you set it. **Without it the backup can't be restored, and Horde can't recover it.** A scheduled-backup passphrase is saved in `app_settings.json` like the API keys: it protects the copies written outside the data folder, not the data folder itself. It is never shown again in Settings or returned by the API; to change it, choose **Change it**. A backup carries it only when the backup is encrypted with that same passphrase (a scheduled one): any other backup leaves it out, so whoever reads that backup can't open the scheduled ones. After restoring such a backup, automatic backups have no passphrase until you set it again.

## Restore a backup { #restore }

A restore **replaces everything** on this Horde with the backup. It cannot merge two libraries.

**On a new install**, the first screen offers **Moving from another Horde? Restore from a backup** below the form that creates the administrator. Once an account exists this is only in Settings.

**On a running install**, use **Settings → System → Backup → Restore**.

1. **Choose the backup.** Either upload the file (up to `HORDE_MAX_UPLOAD_GB`; it is kept on the downloads volume while it waits), or type a folder the server can see and choose **Look for backups**, which lists the backups there (useful for scheduled backups and large files). A protected backup asks for its passphrase.
2. **Check the preview.** Horde reads the backup and checks it before anything changes: when it was made and by which version, how many videos, accounts and playlists, which videos it carries and, for a backup in a folder, how many of them are in the `media/` folder beside it. A damaged or unsafe file is refused here. A backup from a newer Horde is refused with the version to update to first; one from an older Horde is upgraded as it is restored.
3. **Restore.** In Settings, type `RESTORE` to confirm. Horde stops and starts again (Docker's restart policy and the desktop app do this; if you run `uvicorn` by hand, start it again yourself). The page waits and reloads when Horde is back.

While starting, Horde moves the current data aside into `DATA_DIR/restore/previous/`, puts the backup's data in place, and upgrades its database if it came from an older version. If that fails, the previous data goes back, Horde starts as it was, and the error is shown in Settings. The previous data is deleted 7 days after a restore that worked, and never while a restore is still unfinished.

### After a restore

- **Everyone signs in again** with their old password: sessions are not restored.
- **The monitoring token and unused invite links are not restored**: either may have been revoked since the backup was made. Make a new [token](monitoring.md#token) or new invites after a restore.
- **Unfinished downloads are dropped**, so nothing downloads until you say so. Finished download history stays.
- **Model tests that were queued or running are stopped** (Compare models shows them as stopped by a restore), so none spends money on its own.
- **Videos whose file isn't on this server are listed as "Not on disk"** ([Library](../guides/library.md#not-on-disk)): they keep their title, thumbnail, notes, tags, watch history, playlist places and AI data.
- **Video files in the backup are copied back** in the background (Settings shows the progress, as does **Background activity**). Each video turns ready as its file lands. Restore with a backup's `media/` folder unavailable and the copy waits: make it available and restart Horde.
- **The next time an administrator opens Horde**, a **Restore finished** dialog says what came back and how many videos can be downloaded again, and offers **Queue all**. It waits until the video files from the backup are copied back.
- **Settings → System → Backup → Last restore** lists every video that isn't back, and why: it *can't be downloaded again* (imported, and the file wasn't in the backup), it is *not queued*, it is *downloading*, or its *download failed* with the reason. From there: **Queue all**, **Retry failed**, **Show in library**, and **Remove from library**. Queued videos download at the quality closest to the one they had.
- **Automatic backups** keep their settings. A backup folder inside the data folder (the default one is) moves with it; a folder elsewhere is kept as it was, and backups fail with a reason until it exists on this machine. Horde doesn't create it.
- Settings that name hardware (a GPU encoder, for example) come over as they were. Check them on a new machine.

## Volume snapshots instead

If you prefer, back up the two folders Horde uses instead of (or as well as) its own backups:

| Host path | In-container | Contents |
|-----------|--------------|----------|
| `DOWNLOADS_PATH` | `DOWNLOADS_DIR` (`/downloads`) | Media library, imports, subtitle sidecars |
| `DATA_PATH` | `DATA_DIR` (`/app/data`) | `horde.db` (and WAL sidecars `horde.db-wal` / `horde.db-shm`), settings, caches, user fonts/backgrounds, profile pictures |

A consistent snapshot of **both** keeps file paths and database rows aligned. Prefer stopping Horde briefly so SQLite and in-flight `.part` files are quiet; on ZFS/TrueNAS, a dataset snapshot of both mounts is ideal.

If you restore a file into `DATA_PATH` yourself (for example `horde.db`, as root), you do not need to `chown` it: on the next start the container notices any file in the data directory with the wrong owner or group and repairs the ownership.

To restore snapshots:

1. Restore `DATA_PATH` and `DOWNLOADS_PATH` to the mounts Compose expects.
2. Confirm `PUID`/`PGID` can read/write both trees ([permissions](troubleshooting.md)).
3. Start Horde and confirm `/api/health`, then open the library.
4. If you wiped embeddings or changed models, run **Re-embed everything** ([Maintenance](maintenance.md)).

These can be left out of a snapshot and rebuilt: `data/thumbnails/` (for YouTube videos), `data/sprites/`, `feed_meta_cache.json`, `live_channels.json`, `channel_faces.json`, and the embeddings inside `horde.db` (**Re-embed everything**).

## Related

- [Storage layout](storage-layout.md)
- [Environment variables](environment.md)
- [Notifications](notifications.md)
- [Maintenance](maintenance.md)
- [ADR 0057: Backups are database snapshots; restore swaps at startup](../adr/0057-backups-are-snapshots-restored-at-startup.md)
