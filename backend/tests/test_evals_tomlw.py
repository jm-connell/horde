"""The TOML writer that saves a generated eval set in the golden set's format."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from evals import tomlw
from evals.dataset import DATA_DIR


@pytest.mark.parametrize(
    "path", sorted(DATA_DIR.rglob("*.toml")), ids=lambda p: str(p.relative_to(DATA_DIR))
)
def test_every_golden_file_round_trips(path: Path) -> None:
    doc = tomllib.loads(path.read_text(encoding="utf-8"))
    assert tomllib.loads(tomlw.dumps(doc)) == doc


def test_hostile_strings_round_trip() -> None:
    doc = {
        "video": [
            {
                "captions": 'a """ b \\ c\n"quoted"\n\ttab ""',
                "title": "x\u0000y\u007f z",
                "ends": 'quote"',
            }
        ]
    }
    assert tomllib.loads(tomlw.dumps(doc)) == doc


def test_nested_arrays_of_tables_and_lists_round_trip() -> None:
    doc = {
        "video": [
            {
                "video": "a",
                "topics": [["vpn", "wire*"], ["home lab"]],
                "part": [{"at": "first", "about": ["x"], "main": False}],
            },
            {"video": "b", "part": [], "n": 3, "f": 0.5},
        ],
        "query": [{"q": "one", "expect": []}],
    }
    assert tomllib.loads(tomlw.dumps(doc)) == doc


def test_none_is_refused() -> None:
    with pytest.raises(TypeError):
        tomlw.dumps({"a": None})
