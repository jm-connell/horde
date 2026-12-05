# Logging

Horde logs to standard error, so `docker logs horde` (or `docker compose logs -f horde`) shows everything at `HORDE_LOG_LEVEL`. Application messages and uvicorn's access log share one format.

It also keeps a more detailed copy that the administrator reads in Horde itself: see [The server log in the app](#the-server-log-in-the-app).

## Level and format

| Variable | Default | Effect |
|----------|---------|--------|
| `HORDE_LOG_LEVEL` | `INFO` | What standard error shows: `DEBUG`, `INFO`, `WARNING` or `ERROR`. Unknown values fall back to `INFO`. Libraries log at this level everywhere; Horde's own DEBUG lines always reach the server log file. |
| `HORDE_LOG_FORMAT` | `text` | `text` (human readable) or `json` (one object per line), for standard error. The file is always JSON. |

Text lines look like this:

```text
2026-10-15 09:12:31 INFO    app.services.downloads.runner [download-12] (job_id=download-12) started
```

The columns are timestamp, level, logger, thread name, then the correlation IDs when there are any, then the message. JSON lines carry the same fields (`ts`, `level`, `logger`, `thread`, `message`, `request_id`, `job_id`, and `exc_info` for tracebacks), which suits Loki, Vector or any collector that parses JSON.

## Correlating a log line with a request or job

* Every HTTP response has an `X-Request-ID` header. If the client (or your reverse proxy) sends its own `X-Request-ID` of up to 64 letters, digits and `._:-`, Horde reuses it; otherwise it generates one. Every log line written while that request is handled carries `request_id`.
* Download, ffmpeg postprocess, AI and channel-catalog jobs set `job_id` (`download-<id>`, `ai-<id>`, `catalog-<id>`) while they run, so `grep job_id=download-12` follows one download from start to finish.

Uvicorn's access lines carry the same `request_id`, so a proxy log line and the matching Horde access line can be joined on the `X-Request-ID` header.

## The server log in the app

**Settings → System → Server log → Open server log** (the `/logs` page, administrators only) shows what Horde logged, newest line first:

* Horde's own messages down to `DEBUG`, whatever `HORDE_LOG_LEVEL` says, so a routine failure that the console leaves out is there.
* One `http` line per request: method, path, status, size, and how long it took to the first byte and to the end (`GET /api/live/…/seg/312/2446.ts 200, 2.2 MB in 491 ms (first byte 120 ms)`). The query string is never logged.
* `Horde is starting` at each start and `Horde stopped` at a clean stop; a start with no stop before it was a crash or a kill.

Pick the lowest level to show (Everything, Info, Warnings, Errors), filter by any text (message, logger name, request or job ID), or press a line's `req …` or job ID (`download-12`) to see only that request's or job's lines. **Follow new lines** adds what is logged as it happens while you are at the top of the list; scrolled down, the list holds still and a button says how many new lines wait above. After 5,000 followed lines, or when more arrived than it can fetch at once (say the tab was in the background), the list starts again from the newest lines rather than show a hole. **Download** saves the whole kept log as text, in the same format as standard error, to attach to a bug report.

The lines live in `DATA_DIR/logs/horde.log` (`/app/data/logs` in Docker), one JSON object per line, rotated at 10 MB with four older files kept, so about the last 50 MB survive restarts. Every request writes a line, so on a busy server that is a day or two; download the log soon after something goes wrong. Nightly backups do not include it. The API behind the page is `GET /api/system/logs` (`level`, `q`, `request_id`, `job_id`, `cursor`, and `after` to read only newer lines) and `GET /api/system/logs/download`.

If the folder cannot be written (a full disk), standard error says so once and keeps every line; the file picks up again when writing works. Request paths are logged percent-escaped and cut at 300 characters, so no request can add a line of its own. A failed sign-in names the account only when it exists: a name that is no account may be a password typed in the wrong box.

Password reset codes are written to standard error only, never to this file: reading the *host's* log is what proves you own the server ([ADR 0012](../adr/0012-password-reset-through-the-server-log.md), [ADR 0047](../adr/0047-server-log-in-the-app.md)).

## Caught errors are logged, not swallowed

Failures that Horde handles itself (a thumbnail that could not be written, a poll that will retry) are logged at `WARNING` with the traceback, or at `DEBUG` when they are routine and noisy. If something looks wrong in the UI but nothing is on the console, open the server log in the app with **Everything** selected: Horde's `DEBUG` lines are always there. Raise `HORDE_LOG_LEVEL` to `DEBUG` only to see libraries' debug output too.
