"""Reset the database to a fixed library for browser tests.

Imported only when ``HORDE_E2E`` is set. The seeded library has no YouTube URLs,
AI is off, and download dispatch is a no-op, so the suite never calls YouTube
or an AI provider.
"""

from __future__ import annotations

import base64
import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.engine import Engine
from sqlmodel import SQLModel

from .context import AppContext
from .e2e_mode import RUNTIME_MARKER, require_test_runtime

# Short silent clip so the watch page mounts player chrome without a decode error.
# Long enough (20 s) that autoplay does not finish and start the up-next countdown.
#
# The video track is VP9, not H.264: every Chromium build (including the
# codec-less builds used in CI containers) decodes VP9, whereas H.264 needs
# proprietary codecs. Regenerate with:
#   ffmpeg -f lavfi -i color=c=0x1a2540:s=160x90:r=5:d=20 \
#     -f lavfi -i anullsrc=r=8000:cl=mono -t 20 -c:v libvpx-vp9 -b:v 20k \
#     -crf 40 -g 25 -deadline good -cpu-used 8 -pix_fmt yuv420p \
#     -c:a aac -b:a 8k -movflags +faststart seed.mp4
# Specs that need H.264 specifically must say so; none do today.
_MEDIA_BYTES = base64.b64decode(
    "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AAAAAgAAAAEAAABGAAAAAQAAAAEAAABHAAAAAgAAAAEAAABIAAAAAQAAAAEAAABJAAAAAgAAAAEAAABLAAAAAQAAAAEAAABMAAAAAgAAAAEAAABNAAAAAQAAAAEAAABOAAAAAgAAAAEAAABPAAAAAQAAAAEAAABQAAAAAgAAAAEAAABRAAAAAQAAAAEAAABSAAAAAgAAAAEAAABUAAAAAQAAAAEAAABVAAAAAgAAAAEAAABWAAAAAQAAAAEAAABXAAAAAgAAAAEAAABYAAAAAQAAAAEAAABZAAAAAgAAAAEAAABbAAAAAQAAAAEAAABcAAAAAgAAAAEAAABdAAAAAQAAAAEAAABeAAAAAgAAAAEAAABfAAAAAQAAAAEAAABgAAAAAgAAAAEAAABhAAAAAQAAAAEAAABiAAAAAgAAAAEAAABkAAAAAQAAAAEAAABlAAAAAgAAAAEAAAKMc3RzegAAAAAAAAAAAAAAngAAABUAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAABpHN0Y28AAAAAAAAAZQAAELwAABD7AAARFAAAES0AABFCAAARWwAAEXAAABGJAAARngAAEbcAABHQAAAR5QAAEf4AABITAAASLAAAEkEAABJaAAASbwAAEogAABKhAAAStgAAEs8AABLkAAAS/QAAExIAABMrAAATXwAAE3QAABONAAATogAAE7sAABPQAAAT6QAAE/4AABQXAAAUMAAAFEUAABReAAAUcwAAFIwAABShAAAUugAAFNMAABToAAAVAQAAFRYAABUvAAAVRAAAFV0AABVyAAAViwAAFb8AABXUAAAV7QAAFgIAABYbAAAWMAAAFkkAABZiAAAWdwAAFpAAABalAAAWvgAAFtMAABbsAAAXAQAAFxoAABczAAAXSAAAF2EAABd2AAAXjwAAF6QAABe9AAAX1gAAF+sAABgfAAAYNAAAGE0AABhiAAAYewAAGJAAABipAAAYwgAAGNcAABjwAAAZBQAAGR4AABkzAAAZTAAAGWUAABl6AAAZkwAAGagAABnBAAAZ1gAAGe8AABoEAAAaHQAAGjYAABpLAAAAGnNncGQBAAAAcm9sbAAAAAIAAAAB//8AAAAcc2JncAAAAAByb2xsAAAAAQAAAJ4AAAABAAAAYnVkdGEAAABabWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAtaWxzdAAAACWpdG9vAAAAHWRhdGEAAAABAAAAAExhdmY2MC4xNi4xMDAAAAAIZnJlZQAACZ9tZGF03gIATGF2YzYwLjMxLjEwMgACMEAOgkmDQgAJ8AWWADgkHBhCAAAwYAAAZz///v1m////kwf//+5WdRUyilzwARggBwEYIAeGAECSnABQwAADYAAAWfmG4AEYIAcBGCAHhgBAkpwATOAAA2AAAFn5huABGCAHhgBAkpwATEAAA2AAAFn5huABGCAHARggB4YAQJKcAEtAAANgAABZ+YbgARggB4YAQJKcAEogAANgAABZ+YbgARggBwEYIAeGAECSnABJAAADYAAAWfmG4AEYIAeGAECSnABIIAADYAAAWfmG4AEYIAcBGCAHhgBAkpwASAAAA2AAAFn5huABGCAHARggB4YAQJKcAEfgAANgAABZ+YbgARggB4YAwJKcAEQgAANgAABZ+YbgARggBwEYIAeGAECSnABHoAADYAAAWfmG4AEYIAeGAECSnABHoAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR4AAA2AAAFn5huABGCAHhgBAkpwAR4AAA2AAAFn5huABGCAHARggB4YAQJKcAEdgAANgAABZ+YbgARggB4YAQJKcAEdgAANgAABZ+YbgARggBwEYIAeGAMCSnABBYAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAECSnABHIAADYAAAWfmG4AEYIAcBGCAHhgBAkpwARyAAA2AAAFn5huABGCAHARggB4JJg0IACfAFlgA4JBwYFgAAMGAAAHi5///N0h////caf///F4c/S6P71LiwARggB4YAQJKcAEeAAANgAABZ+YbgARggBwEYIAeGAECSnABHgAADYAAAWfmG4AEYIAeGAECSnABHgAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR4AAA2AAAFn5huABGCAHhgBAkpwAR2AAA2AAAFn5huABGCAHARggB4YAQJKcAEdgAANgAABZ+YbgARggB4YAQJKcAEdgAANgAABZ+YbgARggBwEYIAeGAECSnABHYAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR2AAA2AAAFn5huABGCAHhgDAkpwAQWAAA2AAAFn5huABGCAHARggB4YAQJKcAEdgAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAwJKcAEFgAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEcgAANgAABZ+YbgARggB4YAQJKcAEcgAANgAABZ+YbgARggBwEYIAeGAECSnABHIAADYAAAWfmG4AEYIAcBGCAHgkmDQgAJ8AWWADgkHBgWAAAwYAAAeLn//83SH///9xp///8Xhz9Lo/vUuLABGCAHhgBAkpwAR2AAA2AAAFn5huABGCAHARggB4YAQJKcAEdgAANgAABZ+YbgARggB4YAQJKcAEdgAANgAABZ+YbgARggBwEYIAeGAECSnABHYAADYAAAWfmG4AEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAMCSnABBYAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgDAkpwAQWAAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAECSnABHIAADYAAAWfmG4AEYIAcBGCAHhgBAkpwARyAAA2AAAFn5huABGCAHARggB4YAQJKcAEcgAANgAABZ+YbgARggB4YAQJKcAEcgAANgAABZ+YbgARggBwEYIAeCSYNCAAnwBZYAOCQcGBYAADBgAAB4uf//zdIf///3Gn///xeHP0uj+9S4sAEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAwJKcAEFgAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAECSnABHQAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEdAAANgAABZ+YbgARggB4YAQJKcAEdAAANgAABZ+YbgARggBwEYIAeGAECSnABHQAADYAAAWfmG4AEYIAeGAMCSnABBYAADYAAAWfmG4AEYIAcBGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHhgBAkpwAR0AAA2AAAFn5huABGCAHARggB4YAQJKcAEcgAANgAABZ+YbgARggB4YAQJKcAEcgAANgAABZ+YbgARggBwEYIAeGAECSnABHIAADYAAAWfmG4AEYIAcBGCAHhgBAkpwARyAAA2AAAFn5huABGCAHhgBAkpwARyAAA2AAAFn5huABGCAHARggBw=="
)


def prepare(ctx: AppContext, mode: str) -> None:
    if not ctx.e2e:
        raise RuntimeError("e2e seed refused: HORDE_E2E is not set")

    from . import models  # noqa: F401 - register tables
    from .database import init_db

    engine = ctx.engine
    paths = ctx.paths
    # Before anything is deleted: only folders a test launcher made are emptied.
    require_test_runtime(paths.data, paths.downloads)
    _empty_dir(paths.downloads)
    from .services.backup.restore import restore_dir

    for extra in (
        paths.thumbnails,
        paths.sprites,
        paths.backgrounds,
        paths.fonts,
        paths.avatars,
        paths.data / "trash",
        # A seeded restore (seed_restored) must not show its dialog in later specs.
        restore_dir(paths),
        paths.data / "model-tests",
    ):
        _empty_dir(extra)

    init_db(engine)
    app_mode = mode == "app"
    # Browsers keep their session cookie across resets, so in app mode the seeded
    # accounts (and their sessions) survive; setup mode starts with nobody.
    _clear_tables(engine, keep_accounts=app_mode)

    _write_settings(paths.data, setup_completed=app_mode)
    ctx.download_queue.reset()

    if not app_mode:
        return

    _seed_accounts(engine)
    _seed_library(paths.downloads, engine)
    _seed_discovery(engine)
    _seed_live(ctx)
    _seed_ask(engine)
    _seed_comments(engine)
    _seed_model_tests(paths.data, engine)


#: Saved YouTube comments of "Cedar Notes" (e2ecedar001): a pinned note from the
#: creator, a thread with replies, and enough others to need "Show more".
E2E_COMMENTS = (
    (
        "c-pin",
        None,
        "Cedar Notes",
        True,
        "Thanks for watching! The zeppelin bit is at 0:42",
    ),
    ("c-glue", None, "Marta", False, "Which glue holds the cedar strips together?"),
    ("c-glue.1", "c-glue", "Cedar Notes", True, "Titebond III, clamped overnight."),
    ("c-glue.2", "c-glue", "Jun", False, "Same here, works great."),
    *(
        (f"c-{n}", None, f"Viewer {n}", False, f"Lovely work, part {n}")
        for n in range(1, 9)
    ),
)


def _seed_comments(engine: Engine) -> None:
    from sqlmodel import Session, select

    from .models import Video
    from .services.comments import fetch, store

    comments = [
        fetch.FetchedComment(
            comment_id=cid,
            parent_comment_id=parent,
            author=author,
            author_is_uploader=creator,
            is_pinned=cid == "c-pin",
            is_hearted=cid == "c-glue",
            like_count=120 if cid == "c-glue" else None,
            text=text,
            published_at=datetime(2024, 6, 1, tzinfo=UTC),
        )
        for cid, parent, author, creator, text in E2E_COMMENTS
    ]
    with Session(engine) as session:
        cedar = session.exec(
            select(Video).where(Video.youtube_id == "e2ecedar001")
        ).one()
        store.apply_result(
            session, cedar, fetch.FetchResult(fetch.SAVED, comments, total_count=2400)
        )


#: An Ask channel: "the timing belt" is said at 0:42 of e2ecedar001, which is
#: also the library's "Cedar Notes" (so its references open the library copy).
E2E_ASK_VTT = "WEBVTT\n\n" + "\n".join(
    f"00:00:{s:02d}.000 --> 00:00:{s + 3:02d}.000\n"
    + ("change the timing belt before it snaps" if s == 42 else f"talking {s}")
    + "\n"
    for s in range(0, 60, 3)
)


#: Model output the report must show as text, never as markup.
E2E_HOSTILE_OUTPUT = "<b>bold</b><script>window.__pwned=1</script>"
#: An answer long enough to be clipped behind "Show all".
E2E_LONG_OUTPUT = "The crumb is gummy because the dough was underproofed. " * 360

_E2E_TEST_SET = {
    "corpus/library.toml": """[[video]]
id = "1"
title = "Why Your Sourdough Is Dense"
channel = "Crumb Theory"
captions = "Do the poke test. A weak starter. Shaping the loaf. The bake."

[video.summary]
facts = [["poke test"], ["weak starter", "starter"]]

[[video]]
id = "2"
title = "Truing a Wheel at Home"
channel = "Spoke & Chain"
captions = "Spoke tension. A truing stand. Dish the wheel."

[video.summary]
facts = [["spoke tension"], ["truing stand"]]
""",
    "tags.toml": """[[video]]
video = "1"
topics = [["sourdough", "bread"], ["proofing"]]

[[video]]
video = "2"
topics = [["wheel truing"], ["spokes"]]
""",
    "chapters.toml": """[[video]]
video = "1"

[[video.part]]
at = "Okay now let's talk about shaping"
about = ["shaping"]
main = true
""",
    "queries.toml": """[[query]]
q = "gummy bread crumb problems"
kind = "paraphrase"
expect = ["1"]

[[query]]
q = "how tight should spokes be"
kind = "caption"
expect = ["2"]
""",
    "ask/questions.toml": """[[question]]
id = "1-q1-page"
type = "video"
q = "How do you tell if the dough is proofed?"
route = "video"
video = "1"
sources = ["1"]
reference = "Do the poke test: press a floured finger in about a centimetre."

[[question.fact]]
says = "The poke test"
any = ["poke test"]

[[question]]
id = "2-q1-page"
type = "video"
q = "How do you true a wheel at home?"
route = "video"
video = "2"
sources = ["2"]
reference = "Check the spoke tension and true it on a truing stand."

[[question.fact]]
says = "Check the spoke tension"
any = ["spoke tension"]

[[question.fact]]
says = "Use a truing stand"
any = ["truing stand"]
""",
}


def _e2e_report(models: tuple[str, str]) -> dict[str, object]:
    """A background run's report as ``evals/library/run.py`` writes it."""
    first, second = models

    def summary(text: str, coverage: float, missing: list[str]) -> dict[str, object]:
        return {
            "coverage": coverage,
            "missing": missing,
            "avoid": [],
            "words": len(text.split()),
            "length_ok": True,
            "opening_ok": True,
            "text": text,
            "cost": 0.0004,
            "seconds": 2.1,
        }

    def result(kind: str, metrics: dict[str, object], **records: object):
        return {
            "kind": kind,
            "model": "",
            "base_url": "https://openrouter.ai/api/v1",
            "metrics": metrics,
            "usage": {"usd_per_1000": 0.41, "median_seconds": 2.1},
            **records,
        }

    results = {
        first: {
            "summary": result(
                "summary",
                {"n": 2, "coverage": 1.0, "clean": 1.0},
                videos={
                    "1": summary(E2E_HOSTILE_OUTPUT + " Do the poke test.", 1.0, []),
                    "2": summary("Check spoke tension on a truing stand.", 1.0, []),
                },
            ),
            "tags": result(
                "tags",
                {"n": 2, "topics": 1.0},
                videos={
                    "1": {"tags": ["sourdough", "proofing"], "topics": 1.0},
                    "2": {"tags": ["wheel truing", "spokes"], "topics": 1.0},
                },
            ),
        },
        second: {
            "summary": result(
                "summary",
                {"n": 2, "coverage": 0.5, "clean": 1.0},
                videos={
                    "1": summary(E2E_LONG_OUTPUT, 0.5, ["weak starter"]),
                    "2": summary("A video about bikes.", 0.5, ["truing stand"]),
                },
            ),
            "tags": {"error": "AI provider rate limited the request"},
        },
    }
    for model, jobs in results.items():
        for job in jobs.values():
            if "kind" in job:
                job["model"] = model
    return {
        "setting": "background",
        "models": list(models),
        "judge_model": None,
        "test_set": {"writer_model": "openai/gpt-6.1-terra"},
        "keys": dict(_E2E_TEST_SET),
        "results": results,
        "cost_usd": {first: 0.0031, second: 0.0012},
        "seconds": {first: 18.4, second: 25.0},
        "started_at": "2026-12-06T10:05:00+00:00",
        "finished_at": "2026-12-06T10:06:00+00:00",
    }


def _e2e_assistant_report(model: str) -> dict[str, object]:
    """An Assistant run's report: an Ask answer right in other words than the
    key's, one the judge found partly right, and two answers about Horde: one
    with a button that does not work, one the judge gave half a point."""
    answer = (
        "Press the dough gently with a floured finger; it should spring back slowly."
    )

    def judged(verdict: str, facts: list[bool]) -> dict[str, object]:
        return {
            "verdict": verdict,
            "declines": False,
            "facts": facts,
            "statements": 1,
            "supported": 1,
            "unsupported": [],
            "cited": 0,
            "cited_ok": 0,
        }

    return {
        "setting": "assistant",
        "models": [model],
        "judge_model": "openai/gpt-6-luna",
        "test_set": {"writer_model": "openai/gpt-6.1-terra"},
        "keys": dict(_E2E_TEST_SET),
        "results": {
            model: {
                "ask": {
                    "kind": "ask",
                    "model": model,
                    "base_url": "https://openrouter.ai/api/v1",
                    "metrics": {
                        "answers": {"n": 2, "score": 0.75},
                        "judged": {"n": 2, "read": 1.0},
                    },
                    "usage": {"usd_per_1000": 1.2, "median_seconds": 6.0},
                    "questions": {
                        "1-q1-page": {
                            "answer": answer,
                            "route_ok": True,
                            "missing": [],
                            "cost": 0.0012,
                            "seconds": 6.0,
                            "judge": judged("right", [True]),
                            "points": 1.0,
                        },
                        "2-q1-page": {
                            "answer": "Put the wheel in a truing stand and spin it.",
                            "route_ok": True,
                            "missing": ["Check the spoke tension"],
                            "cost": 0.0011,
                            "seconds": 5.0,
                            "judge": judged("partly", [False, True]),
                            "points": 0.5,
                        },
                    },
                },
                "help": {
                    "kind": "help",
                    "model": model,
                    "base_url": "https://openrouter.ai/api/v1",
                    "judge_model": "openai/gpt-6-luna",
                    "metrics": {
                        "answers": {"n": 2, "real": 0.5, "score": 0.25},
                        "overall": {"n": 2, "score": 0.25},
                        "judged": {"n": 2, "read": 1.0},
                    },
                    "usage": {"usd_per_1000": 0.9, "median_seconds": 4.0},
                    "questions": {
                        "restore-deleted": {
                            "answer": "Restore it from [[setting:recycle-bin]].",
                            "tokens": ["setting:recycle-bin"],
                            "real": False,
                            "words": 4,
                            "answerable": True,
                            "linked": False,
                            "cost": 0.0009,
                            "seconds": 4.0,
                            "judge": {
                                "verdict": "right",
                                "facts": [True, True],
                                "why": "It says where the video is.",
                            },
                            "missing": [],
                            "points": 0.0,
                        },
                        "change-password": {
                            "answer": "Open your account: [[page:account]].",
                            "tokens": ["page:account"],
                            "real": True,
                            "words": 4,
                            "answerable": True,
                            "linked": True,
                            "cost": 0.0008,
                            "seconds": 3.0,
                            "judge": {
                                "verdict": "partly",
                                "facts": [],
                                "why": "It opens the account page but not Password.",
                            },
                            "missing": [],
                            "points": 0.5,
                        },
                    },
                },
            }
        },
        "cost_usd": {model: 0.0019},
        "seconds": {model: 9.0},
        "started_at": "2026-12-06T10:06:00+00:00",
        "finished_at": "2026-12-06T10:06:30+00:00",
    }


def _seed_model_tests(data: Path, engine: Engine) -> None:
    """Settings -> AI -> Model tests: a two-video test set, the job that wrote
    it, finished Background and Assistant runs with their reports and a
    failed Assistant run."""
    from sqlmodel import Session

    from .models import ModelTestKind, ModelTestRun, ModelTestStatus, require_id

    root = data / "model-tests"
    folder = root / "test-set"
    for name, text in _E2E_TEST_SET.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    about = {
        "writer_model": "openai/gpt-6.1-terra",
        "written_at": "2026-12-06T10:00:00+00:00",
        "sampled": 3,
        "videos": [
            {
                "id": "1",
                "title": "Why Your Sourdough Is Dense",
                "channel": "Crumb Theory",
            },
            {"id": "2", "title": "Truing a Wheel at Home", "channel": "Spoke & Chain"},
        ],
        "dropped": [
            {
                "video": "3",
                "title": "Lo-fi beats to bake to",
                "reason": "chapters: its captions read like song lyrics",
            }
        ],
        "cost_usd": 0.21,
        "counts": {"summary": 2, "tags": 2, "chapters": 1, "search": 2, "ask": 2},
        "caption_chars": 9000,
    }
    (folder / "about.json").write_text(json.dumps(about), encoding="utf-8")
    at = datetime(2026, 12, 6, 10, tzinfo=UTC)
    models = ("deepseek/deepseek-v4.1-flash", "z-ai/glm-5.3-flash")
    with Session(engine) as session:
        rows = [
            ModelTestRun(
                kind=ModelTestKind.test_set,
                status=ModelTestStatus.done,
                models=json.dumps(["openai/gpt-6.1-terra"]),
                writer_model="openai/gpt-6.1-terra",
                sample_size=30,
                cost_usd=0.21,
                estimate_low_usd=0.18,
                estimate_high_usd=0.31,
                created_at=at,
                started_at=at,
                finished_at=at + timedelta(minutes=4),
            ),
            ModelTestRun(
                kind=ModelTestKind.background,
                status=ModelTestStatus.done,
                models=json.dumps(list(models)),
                progress_step="done",
                progress_done=10,
                progress_total=10,
                cost_usd=0.0043,
                estimate_low_usd=0.003,
                estimate_high_usd=0.008,
                created_at=at + timedelta(minutes=5),
                started_at=at + timedelta(minutes=5),
                finished_at=at + timedelta(minutes=6),
            ),
            ModelTestRun(
                kind=ModelTestKind.assistant,
                status=ModelTestStatus.done,
                models=json.dumps([models[0]]),
                judge_model="openai/gpt-6-luna",
                progress_step="done",
                progress_done=3,
                progress_total=3,
                cost_usd=0.0019,
                estimate_low_usd=0.001,
                estimate_high_usd=0.004,
                created_at=at + timedelta(minutes=6),
                started_at=at + timedelta(minutes=6),
                finished_at=at + timedelta(minutes=6, seconds=30),
            ),
            ModelTestRun(
                kind=ModelTestKind.assistant,
                status=ModelTestStatus.failed,
                models=json.dumps(["z-ai/glm-5.3-flash"]),
                judge_model="openai/gpt-6-luna",
                cost_usd=0.0002,
                error="AI provider rejected credentials (auth)",
                created_at=at + timedelta(minutes=7),
                started_at=at + timedelta(minutes=7),
                finished_at=at + timedelta(minutes=7),
            ),
        ]
        session.add_all(rows)
        session.commit()
        reports_of = {
            require_id(rows[1]): _e2e_report(models),
            require_id(rows[2]): _e2e_assistant_report(models[0]),
        }
    reports = root / "runs"
    reports.mkdir(parents=True, exist_ok=True)
    for run_id, report in reports_of.items():
        (reports / f"{run_id}.json").write_text(json.dumps(report), encoding="utf-8")


def _seed_ask(engine: Engine) -> None:
    from sqlmodel import Session

    from .models import KbChannel, KbChannelStatus, KbVideo, require_id
    from .services.knowledge import captions, indexing

    with Session(engine) as session:
        channel = KbChannel(
            channel_url="https://youtube.com/@northwind",
            channel_name="Northwind",
            status=KbChannelStatus.ready,
        )
        session.add(channel)
        session.commit()
        session.refresh(channel)
        video = KbVideo(
            kb_channel_id=require_id(channel),
            yt_id="e2ecedar001",
            title="Cedar Notes",
            published_at="2023-04-01T00:00:00Z",
        )
        session.add(video)
        session.commit()
        indexing.apply_result(
            session, video, captions.CaptionResult(captions.FETCHED, vtt=E2E_ASK_VTT)
        )


#: Videos Recommended "found on YouTube" for the admin: (id, title, channel,
#: the search that found it). Two channels with two videos each, so both are
#: suggested as channels to follow (tagged with their search).
E2E_DISCOVERED = (
    (
        "discover001",
        "Night sky timelapse from a lighthouse",
        "Northern Skies",
        "night sky",
    ),
    ("discover002", "Tracking the aurora by hand", "Northern Skies", "night sky"),
    ("discover003", "Rock pools at low tide", "Tidepool Notes", "rock pools"),
    ("discover004", "What lives under a harbor pier", "Tidepool Notes", "rock pools"),
)


def _seed_discovery(engine: Engine) -> None:
    """Search hits for the admin (there is no gatherer offline)."""
    from sqlmodel import Session

    from .models import DiscoveryHit, DiscoveryVideo, require_id
    from .services.auth import accounts

    published = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    with Session(engine) as session:
        admin = accounts.get_by_username(session, "admin")
        if admin is None:
            raise RuntimeError("the seeded admin account is missing")
        for rank, (yt_id, title, channel, query) in enumerate(E2E_DISCOVERED):
            row = DiscoveryVideo(
                yt_id=yt_id,
                url=f"https://www.youtube.com/watch?v={yt_id}",
                title=title,
                channel=channel,
                channel_url="https://www.youtube.com/@"
                + channel.lower().replace(" ", ""),
                duration=600.0,
                view_count=48_000,
                published_at=published,
            )
            session.add(row)
            session.flush()
            session.add(
                DiscoveryHit(
                    user_id=require_id(admin),
                    discovery_video_id=require_id(row),
                    source="search",
                    seed=query,
                    rank=rank,
                )
            )
        session.commit()


#: A channel the browser suite can follow; the live directory says it is live.
E2E_LIVE_CHANNEL = "https://youtube.com/@hordelive"


def _seed_live(ctx: AppContext) -> None:
    """One live broadcast in the directory (there is no live poller offline)."""
    import time

    from .services.live.directory import ChannelLiveState
    from .services.live.page import LiveBroadcast

    never_stale = time.time() + 10 * 365 * 86400
    ctx.live.directory.retain(set())
    ctx.live.directory.seed(
        [
            ChannelLiveState(
                channel_url=E2E_LIVE_CHANNEL,
                channel_name="Horde Live",
                broadcast=LiveBroadcast(
                    video_id="hordelive01",
                    title="Late night speedruns",
                    channel_name="Horde Live",
                    game="Celeste",
                    viewers=1234,
                    started_at=None,
                ),
                checked_at=never_stale,
                confirmed_at=never_stale,
            )
        ]
    )


#: Accounts every app-mode e2e run starts with: (username, password, admin, grants).
#: ``viewer`` can watch and nothing else, to exercise permission-gated screens.
E2E_ACCOUNTS = (
    ("admin", "e2e-admin-password", True, ()),
    ("member", "e2e-member-password", False, None),  # None = default grants
    ("viewer", "e2e-viewer-password", False, ("use_ai",)),
)
_ACCOUNT_TABLES = {"users", "user_sessions"}


def _clear_tables(engine, *, keep_accounts: bool = False) -> None:
    """Empty every table (children first) but keep the migrated schema."""
    with engine.begin() as conn:
        for table in reversed(SQLModel.metadata.sorted_tables):
            if keep_accounts and table.name in _ACCOUNT_TABLES:
                continue
            conn.execute(table.delete())
        if keep_accounts:
            conn.exec_driver_sql(
                "DELETE FROM sqlite_sequence WHERE name NOT IN ('users', 'user_sessions')"
            )
        else:
            conn.exec_driver_sql("DELETE FROM sqlite_sequence")


def _seed_accounts(engine) -> None:
    """Make the seeded accounts exist with known passwords and roles.

    Accounts a test created are removed (their sessions go with them). Existing
    seeded accounts keep their rows, so a browser that signed in earlier stays
    signed in; their password, role and grants are put back.
    """
    from sqlmodel import Session, select

    from .models import User, UserSession, utcnow
    from .services.auth import accounts, passwords, permissions

    seeded = {name for name, *_ in E2E_ACCOUNTS}
    with Session(engine) as session:
        for user in session.exec(select(User)).all():
            if user.username_norm not in seeded:
                session.delete(user)
        session.commit()
        for name, password, is_admin, grants in E2E_ACCOUNTS:
            wanted = permissions.DEFAULT_PERMISSIONS if grants is None else set(grants)
            account = accounts.get_by_username(session, name)
            if account is None:
                accounts.create_user(
                    session, name, password, is_admin=is_admin, granted=wanted
                )
                continue
            if not passwords.verify_password(password, account.password_hash):
                account.password_hash = passwords.hash_password(password)
            account.is_admin = is_admin
            account.disabled = False
            account.permissions = permissions.dump(wanted)
            account.avatar_version = None
            account.share_downloads = True
            account.allowed_channels = None
            account.totp_secret = None
            account.totp_enabled_at = None
            account.totp_last_step = None
            session.add(account)
        # A long run outlives the ten minutes after which the sensitive admin
        # actions ask for the password again: every test starts "just signed in".
        session.execute(update(UserSession).values(reauth_at=utcnow()))
        session.commit()


def age_sessions(engine) -> None:
    """Make every session look last confirmed an hour ago (to test the reauth dialog)."""
    from sqlmodel import Session

    from .models import UserSession, utcnow

    with Session(engine) as session:
        session.execute(
            update(UserSession).values(reauth_at=utcnow() - timedelta(hours=1))
        )
        session.commit()


def _empty_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        if child.name == RUNTIME_MARKER:
            continue  # the next reset checks it again
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def _write_settings(data_dir: Path, *, setup_completed: bool) -> None:
    payload = {
        "setup_completed": setup_completed,
        "download_queue_paused": False,
        "direct_youtube_search": False,
        "youtube_video_search": False,
        "channel_catalog_enabled": False,
        "ai": {"enabled": False, "base_url": "", "connection_version": 2},
        # Non-empty ui skips the client's first-visit settings migration, which
        # would otherwise PATCH defaults over whatever a test just saved.
        "ui": {
            "preview_muted": False,
            "show_card_dates": True,
            "show_description": True,
            "default_library_sort": "added_at",
        },
    }
    (data_dir / "app_settings.json").write_text(json.dumps(payload, indent=2))


def seed_restored(ctx: AppContext) -> None:
    """What a restore leaves behind: two videos whose file did not come back
    (one can be downloaded again, one was imported) and the Restore finished
    prompt, not answered yet."""
    from sqlmodel import Session

    from .models import Video, VideoStatus
    from .services.backup.restore import LAST_RESTORE_FILE, LastRestore, restore_dir
    from .services.comments import fetch, store

    with Session(ctx.engine) as session:
        talk = Video(
            title="Restored talk",
            channel="Northwind",
            file_path="Northwind/2023/Restored talk.mp4",
            source_url="https://www.youtube.com/watch?v=e2erestor01",
            live_status="not_live",
            status=VideoStatus.missing,
            tags="[]",
            duration_sec=240.0,
            file_size=50_000_000,
            height_px=720,
        )
        session.add(talk)
        session.add(
            Video(
                title="Home movie",
                channel=None,
                file_path="imports/Home movie.mp4",
                status=VideoStatus.missing,
                tags="[]",
                duration_sec=60.0,
                file_size=20_000_000,
            )
        )
        session.commit()
        # Its comments are "turned off", so its watch page doesn't ask YouTube.
        store.apply_result(session, talk, fetch.FetchResult(fetch.DISABLED))
    now = datetime.now(UTC)
    report = LastRestore(
        at=now,
        backup_created_at=now - timedelta(days=2),
        horde_version="1.0.0",
        counts={"videos": 8, "users": 3, "playlists": 2, "unrecoverable": 1},
        missing=2,
        media_pending=0,
        error=None,
        answered=False,
    )
    root = restore_dir(ctx.paths)
    root.mkdir(parents=True, exist_ok=True)
    (root / LAST_RESTORE_FILE).write_text(
        json.dumps(report.to_dict()), encoding="utf-8"
    )


def _seed_library(downloads: Path, engine: Engine) -> None:
    from sqlmodel import Session

    from .models import (
        DownloadJob,
        JobStatus,
        Playlist,
        PlaylistItem,
        PlaylistSource,
        UserVideoState,
        Video,
        VideoStatus,
        require_id,
    )
    from .services.auth import accounts

    now = datetime.now(UTC).replace(second=0, microsecond=0)
    yesterday = now - timedelta(days=1)
    published = datetime(2024, 5, 14, 12, tzinfo=UTC)
    chapters = json.dumps(
        [
            {"start_sec": 0, "title": "Cold open"},
            {"start_sec": 42, "title": "Main theme"},
        ]
    )

    def video(**fields) -> Video:
        rel = fields["file_path"]
        dest = downloads / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_MEDIA_BYTES)
        return Video(
            tags=fields.pop("tags", "[]"),
            status=fields.pop("status", VideoStatus.ready),
            duration_sec=fields.pop("duration_sec", 120.0),
            file_size=fields.pop("file_size", 256),
            **fields,
        )

    with Session(engine) as session:
        aurora = video(
            title="Aurora Drift",
            channel="Northwind",
            tags=json.dumps(["ambient", "field"]),
            description="Aurora over the ridge line.",
            notes="Watch when it is quiet.",
            file_path="Northwind/2024/Aurora Drift.mp4",
            duration_sec=180,
            file_size=4_000_000,
            width_px=1920,
            height_px=1080,
            view_count=1200,
            published_at=published,
            source_chapters=chapters,
        )
        harbor = video(
            title="Harbor Lights",
            channel="Northwind",
            tags=json.dumps(["ambient"]),
            description="Boats at dusk.",
            file_path="Northwind/2024/Harbor Lights.mp4",
            duration_sec=90,
            file_size=2_000_000,
            height_px=720,
        )
        cedar = video(
            title="Cedar Notes",
            channel="Northwind",
            tags=json.dumps(["ambient"]),
            file_path="Northwind/2024/Cedar Notes.mp4",
            # A YouTube link: removed from the server, it stays in its playlist.
            source_url="https://www.youtube.com/watch?v=e2ecedar001",
            # Known not to be a stream, so no spec asks YouTube for its chat replay.
            live_status="not_live",
            duration_sec=200,
            height_px=1080,
        )
        paper = video(
            title="Paper Kites",
            channel="Northwind",
            tags=json.dumps(["ambient"]),
            file_path="Northwind/2024/Paper Kites.mp4",
            duration_sec=60,
            height_px=480,
        )
        kiln = video(
            title="Kiln fire",
            channel="Kiln",
            tags=json.dumps(["craft"]),
            description="A short firing.",
            file_path="Kiln/2024/Kiln fire.mp4",
            duration_sec=300,
            height_px=1080,
        )
        inbox = video(
            title="Unreviewed drop",
            channel=None,
            file_path="inbox/Unreviewed drop.mp4",
            needs_review=True,
            duration_sec=15,
            file_size=512,
        )
        session.add(aurora)
        session.add(harbor)
        session.add(cedar)
        session.add(paper)
        session.add(kiln)
        session.add(inbox)
        session.commit()
        session.refresh(aurora)
        session.refresh(harbor)
        session.refresh(kiln)

        # The admin has watched two videos; nobody else has watched anything.
        admin = accounts.get_by_username(session, "admin")
        if admin is None:
            raise RuntimeError("the seeded admin account is missing")
        session.add(
            UserVideoState(
                user_id=require_id(admin),
                video_id=require_id(aurora),
                position_sec=40,
                last_watched_at=now,
            )
        )
        session.add(
            UserVideoState(
                user_id=require_id(admin),
                video_id=require_id(harbor),
                position_sec=15,
                last_watched_at=yesterday,
            )
        )
        session.commit()
        _seed_watch_time(
            session,
            require_id(admin),
            {v.title: v for v in (aurora, harbor, cedar, paper, kiln)},
            now,
        )

        playlist = Playlist(
            name="Evening set",
            source_type=PlaylistSource.user,
            position=0,
            owner_user_id=require_id(admin),
        )
        session.add(playlist)
        session.commit()
        session.refresh(playlist)
        session.add(
            PlaylistItem(
                playlist_id=require_id(playlist),
                video_id=require_id(aurora),
                position=0,
            )
        )
        session.add(
            PlaylistItem(
                playlist_id=require_id(playlist),
                video_id=require_id(harbor),
                position=1,
            )
        )
        # One downloaded video and one that is only streamed.
        later = Playlist(
            name="Watch later",
            source_type=PlaylistSource.user,
            position=1,
            owner_user_id=require_id(admin),
        )
        session.add(later)
        session.commit()
        session.refresh(later)
        session.add(
            PlaylistItem(
                playlist_id=require_id(later),
                video_id=require_id(cedar),
                position=0,
            )
        )
        session.add(
            PlaylistItem(
                playlist_id=require_id(later),
                video_id=None,
                position=1,
                youtube_id="e2estream01",
                url="https://www.youtube.com/watch?v=e2estream01",
                title="Ridge walk",
                channel="Northwind",
                duration_sec=240.0,
            )
        )
        session.add(
            DownloadJob(
                url="https://example.invalid/queued-night-drive",
                quality_preset="1080p",
                status=JobStatus.queued,
                title="Queued night drive",
                channel="Northwind",
                progress=0,
            )
        )
        session.add(
            DownloadJob(
                url="https://example.invalid/failed-extract",
                quality_preset="1080p",
                status=JobStatus.error,
                title="Failed extract",
                channel="Northwind",
                error="Sign in to confirm you're not a bot",
                error_kind="bot",
                progress=0,
            )
        )
        session.add(
            DownloadJob(
                url="https://example.invalid/finished-kiln",
                quality_preset="1080p",
                status=JobStatus.completed,
                title="Finished kiln tour",
                channel="Kiln",
                video_id=kiln.id,
                progress=1,
            )
        )
        session.commit()


#: The admin's watching for the History stats: (days ago, video, UTC hour,
#: minutes, finished). Today and the three days before make a four-day streak;
#: the last seven days hold 119 minutes; Kiln narrowly leads the last 30 days.
WATCH_TIME_SEED: tuple[tuple[int, str, int, int, bool], ...] = (
    (0, "Aurora Drift", 19, 12, False),
    (0, "Harbor Lights", 20, 6, True),
    (1, "Kiln fire", 21, 25, True),
    (2, "Cedar Notes", 18, 9, False),
    (2, "Aurora Drift", 22, 14, False),
    (3, "Paper Kites", 7, 4, True),
    (5, "Kiln fire", 20, 31, False),
    (6, "Aurora Drift", 13, 18, True),
    (8, "Harbor Lights", 19, 11, False),
    (8, "Cedar Notes", 20, 16, True),
    (9, "Kiln fire", 21, 20, False),
    (11, "Paper Kites", 8, 3, False),
    (12, "Aurora Drift", 20, 22, False),
    (13, "Kiln fire", 19, 27, True),
    (13, "Harbor Lights", 21, 8, False),
    (15, "Cedar Notes", 12, 13, False),
    (16, "Kiln fire", 20, 35, False),
    (18, "Aurora Drift", 19, 9, False),
    (19, "Harbor Lights", 22, 15, True),
    (20, "Kiln fire", 18, 44, True),
    (22, "Paper Kites", 9, 5, False),
    (23, "Cedar Notes", 21, 19, False),
    (25, "Aurora Drift", 20, 26, False),
    (26, "Kiln fire", 19, 33, False),
    (41, "Cedar Notes", 20, 21, True),
    (58, "Aurora Drift", 21, 40, True),
    (96, "Kiln fire", 19, 52, True),
    (150, "Harbor Lights", 20, 17, False),
)


def _seed_watch_time(session, admin_id: int, videos: dict, now: datetime) -> None:
    from .models import UserWatchTime

    today = now.replace(hour=0, minute=0)
    for days_ago, title, hour, minutes, finished in WATCH_TIME_SEED:
        video = videos[title]
        session.add(
            UserWatchTime(
                user_id=admin_id,
                video_id=video.id,
                channel=video.channel,
                hour_start=today - timedelta(days=days_ago) + timedelta(hours=hour),
                seconds=minutes * 60.0,
                finished=1 if finished else 0,
            )
        )
    session.commit()


#: Channel of the filler videos ``add_bulk_videos`` creates.
BULK_CHANNEL = "Bulkland"


def add_bulk_videos(engine: Engine, count: int) -> None:
    """Insert ``count`` ready videos in ``BULK_CHANNEL`` (rows only, no media files).

    Every ten videos share one ``added_at`` and one duration, so paging has to
    break ties in the sort key to avoid dropping or repeating a video.
    """
    from sqlmodel import Session

    from .models import Video, VideoStatus

    base = datetime(2023, 1, 1, tzinfo=UTC)
    with Session(engine) as session:
        session.add_all(
            Video(
                title=f"Bulk video {i:04d}",
                channel=BULK_CHANNEL,
                file_path=f"{BULK_CHANNEL}/bulk-{i:04d}.mp4",
                status=VideoStatus.ready,
                duration_sec=float(30 + (i // 10)),
                added_at=base + timedelta(minutes=i // 10),
            )
            for i in range(count)
        )
        session.commit()
