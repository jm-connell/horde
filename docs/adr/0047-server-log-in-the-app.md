# 0047: The server log is kept in a file and read in the app

Status: Accepted

## Context

When something goes wrong (a live stream that stalls, a download that fails), the first question is what the server logged. Horde logged only to standard error, so the answer meant `docker logs horde` on the host: a shell and an SSH key the administrator often does not have at hand, and nothing left of the run before a restart. The console also held only `HORDE_LOG_LEVEL` (INFO by default), while many routine failures are logged at DEBUG, and uvicorn's access line gives no timings, so a slow request looked like any other.

## Decision

- **Every record also goes to a file**, `DATA_DIR/logs/horde.log`, one JSON object per line, rotated at 10 MB with four older files kept (about 50 MB). `lifespan` installs the handler on the root logger as soon as the data folder exists and removes it last (`services/server_log.py`). Each line carries `seq`, a number that grows by one per record and carries on across restarts; it orders the lines and is what cursors hold. The console is unchanged.
- **The file is detailed.** Horde's own loggers (`app.*`) always make DEBUG records; the console handler drops what is below `HORDE_LOG_LEVEL`, the file keeps them. Libraries stay at `HORDE_LOG_LEVEL`. The request middleware adds one `app.http` DEBUG line per request: method, path (never the query string, which can carry a signed media token), status, bytes sent, time to the first byte and to the end. Uvicorn's access line stays on the console only.
- **The administrator reads it in the app**, on the Server log page (`/logs`, linked from Settings → System): newest first, filtered by level, text or one request, following new lines, with a download of the whole kept log as text. `GET /api/system/logs` and `GET /api/system/logs/download` are admin-only.
- **Password reset codes stay out of it.** [ADR 0012](0012-password-reset-through-the-server-log.md) rests on "whoever can read the log controls the host". A page any signed-in administrator can open is not that, so the code line is logged with `extra=CONSOLE_ONLY` and reaches standard error only.

**Rejected:** an in-memory ring buffer. It is lost exactly when it matters most (a crash, a restart that "fixed" it), and keeping a day of DEBUG lines in memory costs far more than reading them back from disk when the page asks.

## Consequences

- Diagnosing needs no shell, and the run before a restart is still there; a "Horde is starting" line with no "Horde stopped" before it marks a crash.
- About 50 MB of the data folder holds the log. Nightly backups copy only the database, so they do not grow. With a line per request, a busy server keeps a day or two; keeping warnings longer than routine lines would need a second file, left until it is missed.
- Readers read a file whole and close it before using it, and rotation moves the live file first, because on Windows (the desktop app) a file held open cannot be renamed.
- Request paths are percent-escaped and cut, and a failed sign-in names only accounts that exist: anything a stranger can put in the log is something an administrator reads.
- Making every `app.*` DEBUG record costs a little CPU even when the console would not show it.
- The administrator can read what the log names: user names, client addresses and every request path. It is no new power (they manage those accounts), but a stolen administrator session can read it too.
