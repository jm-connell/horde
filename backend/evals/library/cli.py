"""``python -m evals library write|run --spec FILE``: the app's model-test
jobs. Progress goes to stdout as JSON lines (``progress``, ``cost``, then
``done`` or ``error``); logs go to stderr."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from . import run as runner
from . import writer
from .spec import RunSpec, WriteSpec, read_spec

logger = logging.getLogger(__name__)


def emit(event: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def write(args: argparse.Namespace) -> int:
    """Write a test set from a sample of the library."""
    try:
        spec = read_spec(args.spec)
        if not isinstance(spec, WriteSpec):
            raise ValueError("spec: not a write spec")
        about = writer.write_test_set(spec, emit)
    except Exception as exc:
        logger.warning("writing a test set failed", exc_info=True)
        emit({"event": "error", "detail": str(exc) or type(exc).__name__})
        return 1
    emit({"event": "done", "cost_usd": about["cost_usd"]})
    return 0


def run(args: argparse.Namespace) -> int:
    """Test models for one setting on a written test set."""
    try:
        spec = read_spec(args.spec)
        if not isinstance(spec, RunSpec):
            raise ValueError("spec: not a run spec")
        report = runner.run_tests(spec, emit)
    except Exception as exc:
        logger.warning("a model test failed", exc_info=True)
        emit({"event": "error", "detail": str(exc) or type(exc).__name__})
        return 1
    emit({"event": "done", "cost_usd": round(sum(report["cost_usd"].values()), 6)})
    return 0


def add_commands(commands: Any) -> None:
    """Add ``library write`` (and ``run``) to the evals' command line."""
    library = commands.add_parser(
        "library", help="model tests on a sample of a user's library (run by the app)"
    )
    sub = library.add_subparsers(dest="library_command", required=True)
    cmd = sub.add_parser("write", help=write.__doc__)
    cmd.add_argument("--spec", type=Path, required=True, help="the job's spec file")
    cmd.set_defaults(run=write)
    cmd = sub.add_parser("run", help=run.__doc__)
    cmd.add_argument("--spec", type=Path, required=True, help="the job's spec file")
    cmd.set_defaults(run=run)
