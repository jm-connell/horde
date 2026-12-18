"""``python -m evals``: check the recorded baselines, re-record, or compare models."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from app.services.ai import provider

from . import dataset, harness, judge, metrics, report, tasks
from .cassette import CACHE, Deck, StaleRecording, recorded, slug
from .harness import Setup
from .library import cli as library_cli

DEFAULT_URL = "https://openrouter.ai/api/v1"
#: The key for the endpoint being called. It is sent to whichever endpoint
#: ``--base-url`` names. Unset, ``OPENROUTER_API_KEY`` is used, for OpenRouter
#: only (the app's own rule).
KEY_ENV = "HORDE_EVAL_API_KEY"


def _live(base_url: str) -> httpx.Client:
    key = os.environ.get(KEY_ENV) or provider.env_key_for(base_url)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.Client(
        base_url=base_url, headers=headers, timeout=httpx.Timeout(300.0, connect=10.0)
    )


def _cache(kind: str, base_url: str) -> Path:
    """Where recordings of a run that is not gated are kept: per endpoint (the
    same model name elsewhere is another model) and per eval."""
    return CACHE / slug(httpx.URL(base_url).host) / kind


def _run(
    kind: str,
    model: str,
    setup: Setup,
    directory: Path,
    *,
    live: bool,
    sample: int = 0,
    keep_partial: bool = False,
) -> tuple[dict[str, Any], Deck]:
    """Run the eval ``kind`` on ``model`` with the recordings in ``directory``.
    ``keep_partial``: a run that fails saves what it was answered first, so
    the next one asks only for the rest."""
    client = _live(setup.base_url) if live else None
    deck = Deck(directory, model, live=client, sample=sample)
    try:
        with harness.scratch_library() as session:
            result = tasks.evaluate(kind, session, dataset.load(), deck, model, setup)
        return result, deck
    except Exception:
        if keep_partial:
            deck.save(prune=False)
        raise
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
        kind = old["kind"]
        try:
            new, _ = _run(
                kind,
                old["model"],
                tasks.setup_of(old),
                recorded(kind, old["model"]),
                live=False,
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
                _note(f"baseline updated: {new['model']} ({kind})")
            else:
                problems.append(f"{new['model']} ({kind}): baseline not updated")
            continue
        shown = changed[:40]
        if len(changed) > len(shown):
            shown.append(f"… and {len(changed) - len(shown)} more")
        problems.append(
            f"{new['model']} ({kind}) no longer scores what its baseline "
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


def _listed(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _targets(args: argparse.Namespace, *, gated: bool = False) -> list[tuple[str, str]]:
    """The (eval, model) pairs the flags name: each model of a kind runs every
    eval of that kind, or only those ``--tasks`` lists. ``gated``: only the
    evals whose recordings are committed."""
    only = _listed(args.tasks)
    unknown = [kind for kind in only if kind not in tasks.TASKS]
    if unknown:
        raise SystemExit(
            f"unknown eval: {', '.join(unknown)} (there are: {', '.join(tasks.TASKS)})"
        )
    compared = [kind for kind in only if gated and not tasks.TASKS[kind].gated]
    if compared:
        raise SystemExit(
            f"{', '.join(compared)}: not recorded for the gate, only compared "
            "(python -m evals compare)"
        )
    return [
        (kind, model)
        for kind, task in tasks.TASKS.items()
        if (not only or kind in only) and (task.gated or not gated)
        for model in _listed(getattr(args, f"{task.slot}_models"))
    ]


def _setup(args: argparse.Namespace) -> Setup:
    return Setup(
        base_url=args.base_url or DEFAULT_URL,
        summary_length=getattr(args, "summary_length", None),
        embed_model=args.with_embed_model or harness.EMBED_MODEL,
        judge_model=None if args.no_judge else args.judge_model or judge.MODEL,
    )


def _to_record(
    args: argparse.Namespace, baselines: dict[tuple[str, str], dict[str, Any]]
) -> list[tuple[str, str, Setup]]:
    """What ``record`` runs: the models named or, with none named, every
    model that has a baseline, of the evals ``--tasks`` lists when it lists
    any."""
    named = [
        (kind, model, tasks.narrowed(kind, _setup(args)))
        for kind, model in _targets(args, gated=True)
    ]
    if named:
        return named
    only = _listed(args.tasks)
    return [
        (kind, model, tasks.setup_of(old))
        for (kind, model), old in baselines.items()
        if not only or kind in only
    ]


def record(args: argparse.Namespace) -> int:
    """Ask the live provider for what the recordings lack; rewrite the baselines."""
    baselines = {(b["kind"], b["model"]): b for b in report.load_baselines()}
    status = 0
    results = []
    for kind, model, setup in _to_record(args, baselines):
        try:
            result, deck = _run(kind, model, setup, recorded(kind, model), live=True)
        except (httpx.HTTPError, RuntimeError) as exc:
            _note(f"{model} ({kind}) failed: {exc}")
            status = 1
            continue
        results.append(result)
        # The recording is what the model said, so it is kept either way: a
        # refused baseline can then be accepted without asking the model again.
        deck.save()
        _note(f"recorded {model} ({kind}): ${deck.cost_usd:.4f} of live calls")
        if _may_replace(baselines.get((kind, model)), result, args.accept_regression):
            report.write_baseline(result)
        else:
            status = 1
    if results:
        print(report.render(results))
    return status


def _gated(old: dict[str, Any] | None, setup: Setup, runs: int) -> bool:
    """Whether a comparison run is the one the gate records: it then replays
    from the committed recording, free."""
    return old is not None and tasks.setup_of(old) == setup and runs == 1


def compare(args: argparse.Namespace) -> int:
    """Run the named models over the golden set and print them side by side."""
    results = []
    status = 0
    baselines = {(b["kind"], b["model"]): b for b in report.load_baselines()}
    for kind, model in _targets(args):
        setup = tasks.narrowed(kind, _setup(args))
        # Asking twice only tells something where the answers vary.
        combine = tasks.TASKS[kind].runs
        runs = args.runs if combine else 1
        gated = _gated(baselines.get((kind, model)), setup, runs)
        directory = recorded(kind, model) if gated else _cache(kind, setup.base_url)
        spent = 0.0
        sampled = []
        try:
            for sample in range(runs):
                result, deck = _run(
                    kind,
                    model,
                    setup,
                    directory,
                    live=True,
                    sample=sample,
                    keep_partial=not gated,
                )
                if not gated:
                    # Kept whole: a run with other settings uses other replies.
                    deck.save(prune=False)
                spent += deck.cost_usd
                sampled.append(result)
        except (httpx.HTTPError, RuntimeError) as exc:
            _note(f"{model} ({kind}) failed: {exc}")
            status = 1
            continue
        results.append(combine(sampled) if combine and runs > 1 else sampled[0])
        _note(f"{model} ({kind}): ${spent:.4f} of live calls")
    if results:
        print(report.render(results))
    return status


def _count(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals",
        description="Measure the quality of Horde's AI features on the golden set.",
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
        epilog="With no model named, every model that has a baseline is "
        "re-recorded (of the evals --tasks lists, when it lists any).",
    )
    cmd.set_defaults(run=record)

    compare_cmd = commands.add_parser("compare", help=compare.__doc__)
    compare_cmd.add_argument(
        "--summary-length",
        choices=("short", "medium", "long"),
        help="summarise at this length (default: the app's default, short)",
    )
    compare_cmd.add_argument(
        "--runs",
        type=_count,
        default=1,
        metavar="N",
        help="ask every Ask question, and for the library's categories, N times: "
        "a model does not answer the same way twice, and this shows how much "
        "its score moves",
    )
    compare_cmd.set_defaults(run=compare)

    for sub in (cmd, compare_cmd):
        sub.add_argument(
            "--embed-models", help="embedding models (search), comma separated"
        )
        sub.add_argument(
            "--chat-models",
            help="chat models (summaries, tags, chapters, the duplicate check, "
            "Recommended's searches), comma separated",
        )
        sub.add_argument(
            "--assistant-models",
            help="Assistant models (Ask, questions about Horde, the library's "
            "categories), comma separated",
        )
        sub.add_argument(
            "--judge-models",
            help="models to test as the judge of the Assistant's answers, comma separated",
        )
        sub.add_argument(
            "--tasks",
            help=f"only these evals, comma separated ({', '.join(tasks.TASKS)})",
        )
        sub.add_argument(
            "--with-embed-model",
            metavar="MODEL",
            help="the embedding model Ask searches with and categories are filed "
            f"by (default {harness.EMBED_MODEL})",
        )
        sub.add_argument(
            "--judge-model",
            metavar="MODEL",
            help=f"the model that grades the Assistant's answers (default {judge.MODEL})",
        )
        sub.add_argument(
            "--no-judge",
            action="store_true",
            help="do not grade the Assistant's answers: they get no score",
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

    library_cli.add_commands(commands)

    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
