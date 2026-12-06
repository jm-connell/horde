"""``python -m evals``: check the recorded baselines, re-record, or compare models."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from app.services.ai import provider

from . import dataset, harness, metrics, report
from .cassette import CACHE, CASSETTES, Cassette, StaleRecording, slug

DEFAULT_URL = "https://openrouter.ai/api/v1"
#: The key for the endpoint being called. It is sent to whichever endpoint
#: ``--base-url`` names. Unset, ``OPENROUTER_API_KEY`` is used, for OpenRouter
#: only (the app's own rule).
KEY_ENV = "HORDE_EVAL_API_KEY"

_KINDS = {"embed": "search", "chat": "summary"}


def _live(base_url: str) -> httpx.Client:
    key = os.environ.get(KEY_ENV) or provider.env_key_for(base_url)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.Client(
        base_url=base_url, headers=headers, timeout=httpx.Timeout(300.0, connect=10.0)
    )


def _run(
    kind: str,
    model: str,
    base_url: str,
    directory: Path,
    *,
    live: bool,
    summary_length: str | None = None,
) -> tuple[dict[str, Any], Cassette]:
    client = _live(base_url) if live else None
    try:
        cassette = Cassette(directory, model, live=client)
        with harness.scratch_library() as session:
            result = harness.evaluate(
                kind, session, dataset.load(), cassette, base_url, summary_length
            )
        return result, cassette
    finally:
        if client is not None:
            client.close()


def _note(message: str) -> None:
    print(message, file=sys.stderr)


def _may_replace(old: dict[str, Any] | None, new: dict[str, Any], accept: bool) -> bool:
    """False (and says why) when ``new`` lowers a headline score of ``old``."""
    worse = metrics.regressions(old, new) if old else []
    if not worse or accept:
        return True
    _note(
        f"{new['model']} ({new['kind']}) scores lower than its baseline, which "
        "was left as it is:\n  " + "\n  ".join(worse) + "\nTo keep the lower scores: "
        "python -m evals check --update --accept-regression"
    )
    return False


def check(args: argparse.Namespace) -> int:
    """Replay every committed recording; its scores must equal the baseline."""
    problems: list[str] = []
    results: list[dict[str, Any]] = []
    for old in report.load_baselines():
        try:
            new, _ = _run(
                old["kind"], old["model"], old["base_url"], CASSETTES, live=False
            )
        except StaleRecording as exc:
            problems.append(str(exc))
            continue
        results.append(new)
        changed = report.differences(old, new)
        if not changed:
            continue
        if args.update:
            if _may_replace(old, new, args.accept_regression):
                report.write_baseline(new)
                _note(f"baseline updated: {new['model']} ({new['kind']})")
            else:
                problems.append(f"{new['model']} ({new['kind']}): baseline not updated")
            continue
        shown = changed[:40]
        if len(changed) > len(shown):
            shown.append(f"… and {len(changed) - len(shown)} more")
        problems.append(
            f"{new['model']} ({new['kind']}) no longer scores what its baseline "
            "says:\n  "
            + "\n  ".join(shown)
            + "\nIf the change is intended: python -m evals check --update"
        )
    for problem in problems:
        _note(problem)
    if problems:
        # In the report too: CI shows it as the job summary.
        print("```\n" + "\n\n".join(problems) + "\n```\n")
    if results:
        print(report.render(results))
    return 1 if problems else 0


def _targets(args: argparse.Namespace) -> list[tuple[str, str]]:
    return [
        (_KINDS[flag], model.strip())
        for flag in _KINDS
        for model in (getattr(args, f"{flag}_models") or "").split(",")
        if model.strip()
    ]


def record(args: argparse.Namespace) -> int:
    """Ask the live provider for what the recordings lack; rewrite the baselines."""
    baselines = {(b["kind"], b["model"]): b for b in report.load_baselines()}
    named = _targets(args)
    targets = [(kind, model, args.base_url or DEFAULT_URL) for kind, model in named]
    if not named:
        targets = [
            (kind, model, b["base_url"]) for (kind, model), b in baselines.items()
        ]
    status = 0
    results = []
    for kind, model, base_url in targets:
        try:
            result, cassette = _run(kind, model, base_url, CASSETTES, live=True)
        except (httpx.HTTPError, RuntimeError) as exc:
            _note(f"{model} ({kind}) failed: {exc}")
            status = 1
            continue
        results.append(result)
        # The recording is what the model said, so it is kept either way: a
        # refused baseline can then be accepted without asking the model again.
        cassette.save()
        _note(f"recorded {model} ({kind}): ${cassette.cost_usd:.4f} of live calls")
        if _may_replace(baselines.get((kind, model)), result, args.accept_regression):
            report.write_baseline(result)
        else:
            status = 1
    if results:
        print(report.render(results))
    return status


def compare(args: argparse.Namespace) -> int:
    """Run the named models over the golden set and print them side by side."""
    base_url = args.base_url or DEFAULT_URL
    results = []
    status = 0
    baselines = {(b["kind"], b["model"]): b for b in report.load_baselines()}
    for kind, model in _targets(args):
        # A model the gate records on this endpoint replays from there, free.
        gated = baselines.get((kind, model), {}).get("base_url") == base_url and not (
            kind == "summary" and args.summary_length
        )
        # Other recordings are kept per endpoint: the same model name elsewhere
        # is another model.
        directory = CASSETTES if gated else CACHE / slug(httpx.URL(base_url).host)
        try:
            result, cassette = _run(
                kind,
                model,
                base_url,
                directory,
                live=True,
                summary_length=args.summary_length,
            )
        except (httpx.HTTPError, RuntimeError) as exc:
            _note(f"{model} ({kind}) failed: {exc}")
            status = 1
            continue
        if not gated:
            # Kept whole: a run at another summary length uses other replies.
            cassette.save(prune=False)
        results.append(result)
        _note(
            f"{model} ({kind}): ${cassette.cost_usd:.4f}, {cassette.tokens} tokens "
            "of live calls"
        )
    if results:
        print(report.render(results))
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals",
        description="Measure Horde's search and summary quality on the golden set.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    cmd = commands.add_parser("check", help=check.__doc__)
    cmd.add_argument(
        "--update", action="store_true", help="rewrite baselines that changed"
    )
    cmd.set_defaults(run=check)

    cmd = commands.add_parser(
        "record",
        help=record.__doc__,
        epilog="With no model named, every model that has a baseline is re-recorded.",
    )
    cmd.set_defaults(run=record)

    compare_cmd = commands.add_parser("compare", help=compare.__doc__)
    compare_cmd.add_argument(
        "--summary-length",
        choices=("short", "medium", "long"),
        help="summarise at this length (default: the app's default, short)",
    )
    compare_cmd.set_defaults(run=compare)

    for sub in (cmd, compare_cmd):
        sub.add_argument("--embed-models", help="embedding models, comma separated")
        sub.add_argument(
            "--chat-models", help="chat models (summaries), comma separated"
        )
        sub.add_argument(
            "--base-url",
            help=f"OpenAI-compatible endpoint (default {DEFAULT_URL}); "
            f"its key is read from {KEY_ENV}",
        )
    for sub in (commands.choices["check"], cmd):
        sub.add_argument(
            "--accept-regression",
            action="store_true",
            help="write a baseline even when a headline score went down",
        )

    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
