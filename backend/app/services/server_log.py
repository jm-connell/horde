"""The server log the administrator reads in Horde itself (the Server log page).

Besides standard error (``docker logs``), the process appends every record to
``DATA_DIR/logs/horde.log``, one JSON object per line, rotated at 10 MB with four
older files kept (about 50 MB in all). So it survives restarts and needs no shell.
What the file holds:

* Horde's own loggers (``app.*``) down to DEBUG, whatever ``HORDE_LOG_LEVEL`` is
  (the console keeps that level); other libraries at ``HORDE_LOG_LEVEL``.
* One ``app.http`` line per HTTP request (``request_context``): method, path,
  status, bytes sent, time to the first byte and to the last. Uvicorn's access
  line, which has no timings, stays on the console.
* Not records logged with ``extra=CONSOLE_ONLY``: the password reset code, whose
  proof of ownership is reading the *host's* log (ADR 0012).

Every line starts with ``seq``, which grows by one per record and carries on
across restarts. It orders the lines (rotation can repeat or drop a few while a
read is under way; readers skip anything out of order) and is what cursors hold.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from ..logging_config import CONSOLE_ONLY_ATTR, ContextFilter, JsonFormatter

logger = logging.getLogger(__name__)

LOG_FILE = "horde.log"
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 4
#: The levels a reader filters by (CRITICAL counts as ERROR).
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_LEVEL_NUMBERS = logging.getLevelNamesMapping()
#: About how much text one piece of a download carries.
_CHUNK = 64 * 1024
#: ``seq`` is written first, so a line's place is read without parsing it.
_SEQ_RE = re.compile(rb'^\{"seq": (\d+),')


class _FileFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, CONSOLE_ONLY_ATTR, False):
            return False
        # ``app.http`` has the same request with its timings.
        return record.name != "uvicorn.access"


class _LogFile(RotatingFileHandler):
    """Writes ``{"seq": n, ...JsonFormatter fields}`` lines."""

    def __init__(self, path: Path, last_seq: int) -> None:
        # Opened now (no ``delay``): an unwritable folder fails ``install`` once
        # instead of every record.
        super().__init__(
            path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
        )
        self.seq = last_seq
        self._fields = JsonFormatter()
        self._line: tuple[logging.LogRecord, str] | None = None
        #: Writes are failing (a full disk, the folder gone): said once, not per line.
        self._failing = False
        self._failed_now = False
        self.setLevel(logging.DEBUG)
        self.addFilter(ContextFilter())
        self.addFilter(_FileFilter())

    def emit(self, record: logging.LogRecord) -> None:
        # Runs under the handler's lock, so numbers are never shared.
        self.seq += 1
        self._failed_now = False
        try:
            super().emit(record)
        finally:
            self._line = None  # not keeping the record (and its traceback) alive
        if self._failing and not self._failed_now:
            self._failing = False
            sys.stderr.write(f"server log: writing {self.baseFilename} again\n")

    def handleError(self, record: logging.LogRecord) -> None:
        # One line on standard error per run of failures, not a traceback per
        # record. (Logging from here would come back to this handler.)
        self._failed_now = True
        if not self._failing:
            self._failing = True
            sys.stderr.write(
                f"server log: cannot write {self.baseFilename} "
                f"({sys.exc_info()[1]}); the console still has every line\n"
            )

    def format(self, record: logging.LogRecord) -> str:
        # The rollover check formats the record too; build the line once.
        if self._line is None or self._line[0] is not record:
            fields = {"seq": self.seq, **self._fields.fields(record)}
            self._line = (record, json.dumps(fields, default=str))
        return self._line[1]

    def doRollover(self) -> None:
        """Rotate, moving the live file first.

        The standard order shifts the older files first. On Windows a reader
        that holds the live file open then fails the last move, and each retry
        drops one more older file. Moved first, a failure moves nothing: the
        line goes to the same file and the next record tries again.
        """
        if self.stream:
            self.stream.close()
            self.stream = None  # emit reopens it, as after the stdlib rollover
        base = Path(self.baseFilename)
        moving = base.with_name(f"{base.name}.rotating")
        try:
            os.replace(base, moving)
        except OSError:
            return
        for n in range(self.backupCount - 1, 0, -1):
            older = base.with_name(f"{base.name}.{n}")
            if older.exists():
                self._move(older, base.with_name(f"{base.name}.{n + 1}"))
        self._move(moving, base.with_name(f"{base.name}.1"))

    @staticmethod
    def _move(source: Path, target: Path) -> None:
        try:
            os.replace(source, target)
        except OSError as exc:
            sys.stderr.write(f"server log: could not rotate {source.name} ({exc})\n")


def _end_torn_line(path: Path) -> None:
    """A crash can leave the last line unfinished: end it, so the next run's first
    line is a line of its own."""
    if not path.is_file() or path.stat().st_size == 0:
        return
    with path.open("rb+") as handle:
        handle.seek(-1, os.SEEK_END)
        if handle.read(1) != b"\n":
            handle.write(b"\n")


class ServerLog:
    """The log file handler of one running app (``AppContext.server_log``)."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._handler: _LogFile | None = None

    def install(self) -> None:
        """Start writing the file. A failure leaves only the console log."""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            _end_torn_line(self.directory / LOG_FILE)
            handler = _LogFile(self.directory / LOG_FILE, _last_seq(self.directory))
        except OSError:
            logger.warning(
                "cannot write the server log in %s; it is on the console only",
                self.directory,
                exc_info=True,
            )
            return
        logging.getLogger().addHandler(handler)
        self._handler = handler

    def uninstall(self) -> None:
        handler, self._handler = self._handler, None
        if handler is not None:
            logging.getLogger().removeHandler(handler)
            handler.close()


# --- reading -------------------------------------------------------------------


#: For each lowest level, how the levels it keeps are written in a line
#: (``JsonFormatter`` writes ``"level": "INFO"``), to skip a line unparsed.
_LEVEL_TOKENS = {
    lowest: tuple(
        f'"level": "{name}"'.encode()
        for name in (*LEVELS, "CRITICAL")
        if _LEVEL_NUMBERS[name] >= _LEVEL_NUMBERS[lowest]
    )
    for lowest in LEVELS
}


@dataclass(frozen=True)
class LogFilter:
    """Which records a reader wants."""

    min_level: str = "DEBUG"
    #: Case-insensitive; matched against the message, logger, traceback and IDs.
    text: str = ""
    #: Exactly this request's records.
    request_id: str | None = None
    #: Exactly this job's records.
    job_id: str | None = None

    def matches(self, record: dict[str, Any]) -> bool:
        level = _LEVEL_NUMBERS.get(str(record.get("level")), logging.INFO)
        if level < _LEVEL_NUMBERS[self.min_level]:
            return False
        if self.request_id is not None and record.get("request_id") != self.request_id:
            return False
        if self.job_id is not None and record.get("job_id") != self.job_id:
            return False
        if not self.text:
            return True
        needle = self.text.lower()
        return any(
            needle in str(record.get(key) or "").lower()
            for key in ("message", "logger", "exc_info", "request_id", "job_id")
        )

    def may_match(self, raw: bytes) -> bool:
        """A cheap test on the encoded line before parsing it."""
        for wanted_id in (self.request_id, self.job_id):
            if wanted_id is not None and wanted_id.encode() not in raw:
                return False
        if self.min_level != "DEBUG" and not any(
            token in raw for token in _LEVEL_TOKENS[self.min_level]
        ):
            return False
        # JSON escapes quotes, backslashes and anything not ASCII.
        if self.text and self.text.isascii() and not set(self.text) & {'"', "\\"}:
            return self.text.lower().encode() in raw.lower()
        return True


def files_newest_first(directory: Path) -> list[Path]:
    names = [LOG_FILE, *(f"{LOG_FILE}.{n}" for n in range(1, BACKUP_COUNT + 1))]
    return [directory / name for name in names if (directory / name).is_file()]


def _whole_lines(path: Path) -> list[bytes]:
    """The file's finished lines, read in one go: on Windows a file a reader holds
    open cannot be rotated, so none is held while the lines are used."""
    lines = path.read_bytes().split(b"\n")
    lines.pop()  # after the last newline: nothing, or a line being written
    return lines


def _lines_newest_first(directory: Path) -> Iterator[tuple[int, bytes]]:
    """``(seq, line)`` across the rotated files, each ``seq`` below the last."""
    floor: int | None = None
    for path in files_newest_first(directory):
        try:
            lines = _whole_lines(path)
        except FileNotFoundError:
            continue  # rotated away since it was listed
        except OSError:
            logger.warning("could not read the server log %s", path, exc_info=True)
            continue
        for raw in reversed(lines):
            match = _SEQ_RE.match(raw)
            if match is None:
                continue  # an empty line, or one a crash cut short
            seq = int(match.group(1))
            if floor is not None and seq >= floor:
                continue  # read twice across a rotation
            floor = seq
            yield seq, raw


def _last_seq(directory: Path) -> int:
    for seq, _raw in _lines_newest_first(directory):
        return seq
    return 0


_REQUIRED = ("ts", "level", "logger", "message")


def _parse(raw: bytes) -> dict[str, Any] | None:
    """A line written by ``_LogFile``, or None (a damaged or foreign line)."""
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(record, dict) or not all(
        isinstance(record.get(key), str) for key in _REQUIRED
    ):
        return None
    return record


@dataclass(frozen=True)
class LogPage:
    #: Matching records, newest first.
    items: list[dict[str, Any]]
    #: The ``before`` of the next page; None when nothing older matches.
    older: int | None
    #: The newest line's ``seq`` in the whole log, matching or not (0 when empty):
    #: where a reader following the log asks ``after`` next.
    latest: int


def read(
    directory: Path,
    wanted: LogFilter,
    *,
    before: int | None = None,
    after: int | None = None,
    limit: int = 200,
) -> LogPage:
    """Up to ``limit`` matching records with ``after < seq < before``."""
    items: list[dict[str, Any]] = []
    latest: int | None = None
    for seq, raw in _lines_newest_first(directory):
        if latest is None:
            latest = seq
        if before is not None and seq >= before:
            continue
        if after is not None and seq <= after:
            break
        if not wanted.may_match(raw):
            continue
        record = _parse(raw)
        if record is None or not wanted.matches(record):
            continue
        if len(items) == limit:
            return LogPage(items, items[-1]["seq"], latest or 0)
        items.append(record)
    return LogPage(items, None, latest or 0)


def render_text(record: dict[str, Any]) -> str:
    """One record as the console's text format writes it, traceback included."""
    try:
        when = datetime.fromisoformat(str(record.get("ts"))).strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        )[:-3]
    except ValueError:
        when = str(record.get("ts"))
    ids = " ".join(
        f"{key}={record[key]}" for key in ("request_id", "job_id") if record.get(key)
    )
    line = (
        f"{when} {str(record.get('level')):<7} {record.get('logger')} "
        f"[{record.get('thread')}]{f' ({ids})' if ids else ''} {record.get('message')}"
    )
    for key in ("exc_info", "stack"):
        if record.get(key):
            line += f"\n{record[key]}"
    return line + "\n"


def text_lines(directory: Path) -> Iterator[str]:
    """The whole kept log as text, oldest first (for downloading).

    Every file is read before the first line is rendered: a download takes a
    while, and a rotation meanwhile would shift the names under it.
    """
    files: list[list[bytes]] = []
    for path in files_newest_first(directory):
        try:
            files.append(_whole_lines(path))
        except FileNotFoundError:
            continue
        except OSError:
            logger.warning("could not read the server log %s", path, exc_info=True)
    last = 0
    for lines in reversed(files):
        for raw in lines:
            match = _SEQ_RE.match(raw)
            if match is None or int(match.group(1)) <= last:
                continue
            record = _parse(raw)
            if record is None:
                continue
            last = int(match.group(1))
            yield render_text(record)


def text_chunks(directory: Path, size: int = _CHUNK) -> Iterator[str]:
    """``text_lines`` joined into pieces of about ``size`` characters: a streamed
    response sends each piece from a worker thread, one hop per piece."""
    batch: list[str] = []
    length = 0
    for line in text_lines(directory):
        batch.append(line)
        length += len(line)
        if length >= size:
            yield "".join(batch)
            batch, length = [], 0
    if batch:
        yield "".join(batch)
