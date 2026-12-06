"""Write a TOML document: the golden set's format, for a test set the evals
write from a user's library (``tomllib`` only reads).

Plain values go first in each table, then its tables, then its arrays of
tables (``[[video]]``, ``[[video.part]]``), so the output reads like the
hand-written files. Strings with a line break are written as multi-line
strings. Anything TOML has no value for (``None``) is a ``TypeError``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_SHORT_ESCAPES = {"\b": "\\b", "\f": "\\f", "\r": "\\r", "\n": "\\n"}


def dumps(doc: Mapping[str, Any]) -> str:
    lines: list[str] = []
    _table(lines, (), doc)
    return "\n".join(lines).strip() + "\n"


def _table(lines: list[str], path: tuple[str, ...], table: Mapping[str, Any]) -> None:
    tables = [(k, v) for k, v in table.items() if isinstance(v, Mapping)]
    arrays = [(k, v) for k, v in table.items() if _is_table_array(v)]
    for key, value in table.items():
        if not isinstance(value, Mapping) and not _is_table_array(value):
            lines.append(f"{_key(key)} = {_value(value)}")
    for key, value in tables:
        lines += ["", f"[{_path((*path, key))}]"]
        _table(lines, (*path, key), value)
    for key, items in arrays:
        for item in items:
            lines += ["", f"[[{_path((*path, key))}]]"]
            _table(lines, (*path, key), item)


def _is_table_array(value: Any) -> bool:
    return (
        isinstance(value, Sequence)
        and not isinstance(value, str)
        and bool(value)
        and all(isinstance(item, Mapping) for item in value)
    )


def _path(keys: tuple[str, ...]) -> str:
    return ".".join(_key(k) for k in keys)


def _key(key: str) -> str:
    if not isinstance(key, str):
        raise TypeError(f"a TOML key is a string, not {type(key).__name__}")
    return key if _BARE_KEY.fullmatch(key) else _string(key)


def _value(value: Any) -> str:
    # bool first: it is an int too.
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, Sequence):
        if any(isinstance(item, Mapping) for item in value):
            raise TypeError("a list that mixes tables with other values")
        return "[" + ", ".join(_value(item) for item in value) + "]"
    raise TypeError(f"TOML has no value for {type(value).__name__}")


def _string(text: str) -> str:
    multiline = "\n" in text
    out: list[str] = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n" and multiline:
            out.append("\n")
        elif ch in _SHORT_ESCAPES:
            out.append(_SHORT_ESCAPES[ch])
        elif ch != "\t" and (ord(ch) < 0x20 or ord(ch) == 0x7F):
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    body = "".join(out)
    # A line break right after the opening quotes is not part of the value.
    return f'"""\n{body}"""' if multiline else f'"{body}"'
