"""Run code at the moment another connection has just read a table: how a test
lands a request from the API between a worker's read and its write."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event


@contextmanager
def after_first_read(
    engine: Any, table: str, then: Callable[[], None]
) -> Iterator[None]:
    """Call ``then`` once, right after the first SELECT from ``table`` in the
    block has run. ``then`` should use its own session (another connection)."""
    fired = False

    def after(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        nonlocal fired
        if fired or table not in statement:
            return
        if not statement.lstrip().upper().startswith("SELECT"):
            return
        fired = True
        then()

    event.listen(engine, "after_cursor_execute", after)
    try:
        yield
    finally:
        event.remove(engine, "after_cursor_execute", after)
