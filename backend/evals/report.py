"""Baselines on disk, what differs between two runs, and the report tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import metrics
from .cassette import slug

#: The scores CI must reproduce, one file per recorded model (committed).
BASELINES = Path(__file__).parent / "baselines"


def baseline_path(kind: str, model: str) -> Path:
    return BASELINES / f"{kind}.{slug(model)}.json"


def load_baselines() -> list[dict[str, Any]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(BASELINES.glob("*.json"))
    ]


def write_baseline(result: dict[str, Any]) -> None:
    BASELINES.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, indent=1, ensure_ascii=False)
    path = baseline_path(result["kind"], result["model"])
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def differences(old: Any, new: Any, where: str = "") -> list[str]:
    """One line per value that differs between two results."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: list[str] = []
        for key in sorted(old.keys() | new.keys()):
            at = f"{where} / {key}" if where else str(key)
            if key not in old:
                out.append(f"{at}: new")
            elif key not in new:
                out.append(f"{at}: gone")
            else:
                out += differences(old[key], new[key], at)
        return out
    return [] if old == new else [f"{where}: {_short(old)} → {_short(new)}"]


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 120 else text[:117] + "…"


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def _search_tables(results: list[dict[str, Any]]) -> list[str]:
    first = results[0]["metrics"]
    answerable = first["hybrid"]["all"]["n"]
    unanswerable = first["hybrid"].get("none", {}).get("n", 0)
    lines = [
        "## Search quality",
        "",
        f"How often a right video is in the first results, over {answerable} "
        f"queries with a known answer. *Model alone* is the embedding model's "
        "own ranking; *Search* is what Horde returns (keywords, embeddings and "
        f"its thresholds). *Results when nothing matches* is the average "
        f"number of results for {unanswerable} queries that nothing in the "
        f"library answers. *Related videos* is how many of the first "
        f"{metrics.RELATED} videos listed beside a video are on its subject "
        "(one of the library's eight groups is a mix of subjects, so no "
        "model reaches 100%).",
        "",
    ]
    rows = []
    off = first["keyword"]
    rows.append(
        ["AI off (keywords only)", "", "", "", ""]
        + [_pct(off["all"][k]) for k in ("top1", "top3", "top10")]
        + [str(off.get("none", {}).get("returned", "")), ""]
    )
    for result in results:
        m = result["metrics"]
        rows.append(
            [f"`{result['model']}`", str(result["dim"])]
            + [_pct(m["semantic"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [_pct(m["hybrid"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [
                str(m["hybrid"].get("none", {}).get("returned", "")),
                _score(m["related"], "same_subject"),
            ]
        )
    lines += _table(
        [
            "Embedding model",
            "Dims",
            "Model alone: top 1",
            "top 3",
            "top 10",
            "Search: top 1",
            "top 3",
            "top 10",
            "Results when nothing matches",
            "Related videos on the same subject",
        ],
        rows,
    )
    for result in results:
        m = result["metrics"]
        kinds = [k for k in m["hybrid"] if k not in ("all", "none")] + ["all"]
        lines += ["", f"### `{result['model']}` by kind of query", ""]
        lines += _table(
            [
                "Kind",
                "Queries",
                "AI off: top 10",
                "Model alone: top 1",
                "top 10",
                "Search: top 1",
                "top 3",
                "top 10",
            ],
            [
                [
                    kind,
                    str(m["hybrid"][kind]["n"]),
                    _pct(m["keyword"][kind]["top10"]),
                    _pct(m["semantic"][kind]["top1"]),
                    _pct(m["semantic"][kind]["top10"]),
                    _pct(m["hybrid"][kind]["top1"]),
                    _pct(m["hybrid"][kind]["top3"]),
                    _pct(m["hybrid"][kind]["top10"]),
                ]
                for kind in kinds
            ],
        )
        missed = [
            f"`{q}`"
            for q, record in result["queries"].items()
            if record["hybrid"]["ranks"] and not any(record["hybrid"]["ranks"])
        ]
        if missed:
            lines += ["", f"Search missed {len(missed)}: " + " · ".join(missed)]
    return lines


def _summary_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    lines = [
        "## Summary quality",
        "",
        f"Over {n} videos whose captions have a list of facts a summary must "
        "state, and of wordings it must not use (the sponsor, a claim the "
        "captions refute). Cost and time are what the provider reported and "
        "took when the summaries were recorded.",
        "",
    ]
    return lines + _table(
        [
            "Chat model",
            "Length",
            "Facts covered",
            "No sponsor or refuted claim",
            "Length in range",
            "Opens with the substance",
            "Cost of 1,000 summaries",
            "Seconds each (median)",
        ],
        [
            [f"`{result['model']}`", result["length"]]
            + [
                _pct(result["metrics"][k])
                for k in ("coverage", "clean", "length_ok", "opening_ok")
            ]
            + _usage_cells(result["usage"])
            for result in results
        ],
    )


def _usage_cells(usage: dict[str, Any]) -> list[str]:
    # Only some providers say what a request cost.
    cost = f"${usage['usd_per_1000']:.2f}" if usage["usd_per_1000"] else ""
    return [cost, f"{usage['median_seconds']:.1f}"]


def _score(group: dict[str, Any], key: str) -> str:
    return _pct(group[key]) if key in group else ""


def _ask_usage_cells(usage: dict[str, Any]) -> list[str]:
    cost = f"${usage['usd_per_1000']:.2f}" if usage["usd_per_1000"] else ""
    return [
        cost,
        f"{usage['median_first_seconds']:.1f}",
        f"{usage['median_seconds']:.1f}",
    ]


def _ask_tables(results: list[dict[str, Any]]) -> list[str]:
    m = results[0]["metrics"]
    judges = sorted({r["judge_model"] for r in results if r.get("judge_model")})
    lines = [
        "## Ask quality",
        "",
        f"{int(m['routing']['n'])} questions of different kinds, sent through "
        f"Ask's own routing, search and answering. {int(m['answers']['n'])} are "
        "for channels or for one library video and have an answer key: "
        f"{int(m['answerable']['n'])} that "
        f"the videos answer and {int(m['unanswerable']['n'])} that they do not "
        "(a good answer says so). "
        + (
            f"The judge (`{'`, `'.join(judges)}`) grades each answer by what it "
            "means, against the key and the excerpts the model was given: "
            "good, partly good or wrong, worth 1, ½ and 0 points. The score "
            "is the average. The judge also says whether each statement is in "
            "those excerpts and whether each citation points at one that says "
            "it."
            if judges
            else "No judge graded these runs, so their answers have no score."
        ),
        "",
    ]
    lines += _table(
        [
            "Assistant model",
            "Score",
            "Score where the videos answer it",
            "Score where they do not",
            "Facts stated (judge)",
            "Sent to the right place",
            "In the videos (judge)",
            "Citations hold (judge)",
            "Cost of 1,000 questions",
            "Seconds to first word (median)",
            "Seconds each (median)",
        ],
        [
            [
                f"`{r['model']}`" + (f" ×{r['runs']}" if r.get("runs") else ""),
                _score(r["metrics"]["answers"], "score"),
                _score(r["metrics"]["answerable"], "score"),
                _score(r["metrics"]["unanswerable"], "score"),
                _score(r["metrics"].get("judged", {}), "facts"),
                _score(r["metrics"]["routing"], "right"),
                _score(r["metrics"].get("judged", {}), "faithful"),
                _score(r["metrics"].get("judged", {}), "citations"),
            ]
            + _ask_usage_cells(r["usage"])
            for r in results
        ],
    )
    ungraded = [
        f"`{r['model']}` {_pct(1 - r['metrics']['judged']['read'])}"
        for r in results
        if r["metrics"].get("judged", {}).get("read", 1.0) < 1.0
    ]
    if ungraded:
        lines += [
            "",
            "The judge gave no usable grading for some answers (asked twice), "
            f"and its scores leave those out: {', '.join(ungraded)}.",
        ]
    lines += ["", "### What the prompt asks of every answer", ""]
    lines += _table(
        [
            "Assistant model",
            "Answer in the first sentence",
            "Within the length asked",
            "No times, links, tables or talk of excerpts",
            "No trap wording",
            "Cites a video that holds the answer",
            "Gave an answer",
        ],
        [
            [
                f"`{r['model']}`",
                _score(r["metrics"]["style"], "lead_ok"),
                _score(r["metrics"]["style"], "length_ok"),
                _score(r["metrics"]["style"], "format_ok"),
                _score(r["metrics"]["style"], "no_trap"),
                _score(r["metrics"]["answerable"], "cited_source"),
                _score(r["metrics"]["style"], "answered"),
            ]
            for r in results
        ],
    )
    lines += [
        "",
        "### Search or the model",
        "",
        "A fact missing from an answer is the model's doing only when the "
        "model was given it. Search runs before the model writes, and a "
        "model can change what it finds (which channel a question is sent "
        "to, and for the stronger ones the words searched for). The judge "
        "says which facts an answer states.",
        "",
    ]
    lines += _table(
        [
            "Assistant model",
            "Sent to the right place",
            "Search found the videos",
            "Facts in what the model read",
            "Of those, facts it stated",
            "Facts stated in all",
        ],
        [
            [
                f"`{r['model']}`",
                _score(r["metrics"]["routing"], "right"),
                _score(r["metrics"]["answerable"], "found"),
                _score(r["metrics"]["answerable"], "given"),
                _score(r["metrics"]["answerable"], "used"),
                _score(r["metrics"].get("judged", {}), "facts"),
            ]
            for r in results
        ],
    )
    sampled = [r for r in results if r.get("stability")]
    if sampled:
        lines += [
            "",
            "### How much the score moves between runs",
            "",
            "A model does not answer the same way twice. Each question was "
            "asked several times; the scores above are averages. Here, the "
            "answers the judge graded in every run.",
            "",
        ]
        lines += _table(
            [
                "Assistant model",
                "Runs",
                "Score, lowest to highest run",
                "Same verdict every run",
                "Verdict changed",
            ],
            [
                [
                    f"`{r['model']}`",
                    str(r["runs"]),
                    f"{_pct(s['lowest'])} to {_pct(s['highest'])}",
                    str(s["same"]),
                    str(len(s["varies"])),
                ]
                for r in sampled
                for s in [r["stability"]]
            ],
        )
    kinds = list(results[0]["by_type"])
    lines += [
        "",
        "### Score by kind of question",
        "",
        "The judge's score. For *not-a-channel*: sent to Horde, not to a "
        "channel (1 or 0).",
        "",
    ]
    lines += _table(
        ["Kind", "Questions"] + [f"`{r['model']}`" for r in results],
        [
            [kind, str(results[0]["by_type"][kind]["n"])]
            + [_score(r["by_type"].get(kind, {}), "score") for r in results]
            for kind in kinds
        ],
    )
    for r in results:
        lost = _lost(r)
        if lost:
            lines += ["", f"`{r['model']}` lost points on: " + " · ".join(lost)]
    return lines


def _lost(result: dict[str, Any]) -> list[str]:
    """The questions a run lost points on (sent to the wrong place, or not a
    full mark from the judge), each with what the judge and the checks held
    against it."""
    out = []
    for qid, record in result["questions"].items():
        why = []
        if not record["route_ok"]:
            sent = record["routed"]
            why.append(
                "sent to " + (sent if isinstance(sent, str) else ", ".join(sent))
            )
        judged = record.get("judge", {})
        if judged is None:
            why.append("not graded")
        elif judged and judged["verdict"] != "right":
            why.append(judged["verdict"])
            if record.get("error"):
                why.append("no answer")
            elif record.get("missing"):
                unseen = set(record["missing"]) & set(record.get("unseen", ()))
                why.append(
                    f"{len(record['missing'])} fact(s) not stated"
                    + (f", {len(unseen)} never given to it" if unseen else "")
                )
            if judged["unsupported"]:
                why.append(f"{len(judged['unsupported'])} claim(s) not in the videos")
            if record["avoid"]:
                why.append("trap: " + ", ".join(record["avoid"]))
            if record.get("cited_source") is False:
                why.append("no citation of a video that holds it")
            if not record["answerable"] and not judged["declines"]:
                why.append("did not say the videos lack it")
        if why:
            out.append(f"`{qid}` ({'; '.join(why)})")
    return out


def _judge_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    horde = results[0]["metrics"].get("horde")
    lines = [
        "## Judge agreement",
        "",
        f"{n} answers to Ask questions with known flaws (an invented detail, a "
        "citation of the wrong video, the sponsor reported as advice, an "
        "answer from outside the videos, a good answer in other words), each "
        "marked by a person. A judge is as good as the share of those marks "
        "it gives itself.",
        "",
    ]
    if horde:
        lines += [
            f"Then {horde['n']} answers about Horde and the asker's own things, "
            "marked the same way (a button for another value, true details the "
            "key does not list, saying Horde cannot when it can, a video from "
            "another day given as part of the answer).",
            "",
        ]
    lines += _table(
        [
            "Judge model",
            "Marks it agrees with",
            "Answers graded entirely as marked",
            "Verdict",
            "Declines",
            "Unsupported statement",
            "Wrong citation",
            "Facts stated",
            "Readable replies",
        ]
        + (["Answers about Horde: marks it agrees with"] if horde else [])
        + ["Cost of 1,000 gradings", "Seconds each (median)"],
        [
            [f"`{r['model']}`"]
            + [
                _score(r["metrics"], key)
                for key in (
                    "agreement",
                    "cases",
                    "verdict",
                    "declines",
                    "unsupported",
                    "miscited",
                    "facts",
                    "read",
                )
            ]
            + ([_score(r["metrics"].get("horde", {}), "agreement")] if horde else [])
            + _usage_cells(r["usage"])
            for r in results
        ],
    )
    for r in results:
        missed = [
            f"`{case}` ({', '.join(m for m, ok in graded['agrees'].items() if not ok)})"
            for case, graded in r["cases"].items()
            if not all(graded["agrees"].values())
        ]
        if missed:
            lines += [
                "",
                f"`{r['model']}` differs from the marks on: " + " · ".join(missed),
            ]
    return lines


def _scores_table(
    results: list[dict[str, Any]],
    slot: str,
    columns: dict[str, str],
    usage: list[str],
) -> list[str]:
    """One row per model: the scores named by ``columns`` (score -> heading),
    then what it cost and took (``usage``: those two headings)."""
    return _table(
        [slot, *columns.values(), *usage],
        [
            [f"`{r['model']}`"]
            + [_score(r["metrics"], key) for key in columns]
            + _usage_cells(r["usage"])
            for r in results
        ],
    )


def _tags_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    low, high = metrics.TAG_COUNT
    return [
        "## Tag quality",
        "",
        f"{n} videos tagged from nothing (none of them keeps its tags), each "
        "with the subjects a good set of tags covers. Some also have tags "
        "that other videos of the library already carry and that fit: Horde "
        "offers those and asks for the same spelling, so related videos "
        "share tags.",
        "",
        *_scores_table(
            results,
            "Chat model",
            {
                "topics": "Subjects covered",
                "reused": "Library tags reused",
                "count_ok": f"{low} to {high} tags",
                "short": f"Tags of {metrics.TAG_MAX_WORDS} words or fewer",
            },
            ["Cost of 1,000 videos", "Seconds each (median)"],
        ),
    ]


def _chapters_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    return [
        "## Chapter quality",
        "",
        f"{n} videos whose parts are known. A chapter is at a part when it "
        f"starts within {metrics.CHAPTER_NEAR_SEC} seconds of it. *Changes of "
        "subject found* counts the parts that got a chapter, of as many as "
        "Horde allows a video of that length; a chapter that starts anywhere "
        "else splits a subject in two.",
        "",
        *_scores_table(
            results,
            "Chat model",
            {
                "made": "Made chapters",
                "found": "Changes of subject found",
                "precise": "Chapters that start at a part",
                "titled": "Titles that name their part",
                "titles_ok": f"Titles of {metrics.CHAPTER_TITLE_WORDS} words or fewer",
            },
            ["Cost of 1,000 videos", "Seconds each (median)"],
        ),
    ]


def _duplicates_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    lines = [
        "## Duplicate check",
        "",
        f"{n} pairs of library entries (a re-upload, the same video twice, two "
        "parts of a series, a clip of a longer video, two creators on one "
        "subject, unrelated videos), each with the verdicts a person would "
        "accept. Calling two different videos the same is the costly "
        "mistake: one of them gets deleted.",
        "",
        *_scores_table(
            results,
            "Chat model",
            {
                "right": "Right verdict",
                "caught": "Duplicates caught",
                "false_same": "Different videos called the same",
                "read": "Gave a verdict",
            },
            ["Cost of 1,000 pairs", "Seconds each (median)"],
        ),
    ]
    for r in results:
        wrong = [
            f"`{pair}` ({record['verdict'] or 'no verdict'})"
            for pair, record in r["pairs"].items()
            if not record["right"]
        ]
        if wrong:
            lines += ["", f"`{r['model']}` got wrong: " + " · ".join(wrong)]
    return lines


def _discovery_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    return [
        "## Recommended's searches",
        "",
        f"{n} groups of videos one person watched, each on one subject. In one "
        "request, as Recommended does, the model names every group and writes "
        f"{metrics.DISCOVERY_QUERIES} YouTube searches for more on its "
        "subject.",
        "",
        *_scores_table(
            results,
            "Chat model",
            {
                "enough": f"{metrics.DISCOVERY_QUERIES} usable searches",
                "on_topic": "Searches on the subject",
                "named": "Fitting name",
                "no_channel": "No channel name in a search",
            },
            ["Cost of 1,000 requests", "Seconds a request"],
        ),
    ]


def _categories_table(results: list[dict[str, Any]]) -> list[str]:
    m = results[0]["metrics"]
    lines = [
        "## Invented categories",
        "",
        f"The model reads the library ({int(m['n'])} videos on eight subjects) "
        "and invents its browse categories; Horde then files videos under "
        "them by embedding. Good categories follow the subjects: most videos "
        "are under one, a category holds one subject, every subject has one. "
        "(Horde shows the model a sample of the library, the same for every "
        "model, so a subject can go without a category through no fault of "
        "the model.) One request decides everything here, and the same model "
        "makes five categories one time and fourteen the next: compare with "
        "`--runs`, which shows the average and, in brackets, the fewest and "
        "the most videos filed.",
        "",
    ]
    lines += _table(
        [
            "Chat model",
            "Categories",
            "Videos under a category",
            "Videos that share their category's subject",
            "Subjects with a category of their own",
            "Cost of 1,000 refreshes",
            "Seconds a refresh",
        ],
        [
            [
                f"`{r['model']}`" + (f" ×{r['runs']}" if r.get("runs") else ""),
                f"{r['metrics']['categories']:g}",
                _pct(r["metrics"]["filed"])
                + (
                    " ({} to {})".format(*map(_pct, r["filed_range"]))
                    if r.get("runs")
                    else ""
                ),
            ]
            + [_score(r["metrics"], key) for key in ("pure", "subjects")]
            + _usage_cells(r["usage"])
            for r in results
        ],
    )
    for r in results:
        named = [f"{name} ({len(videos)})" for name, videos in r["categories"].items()]
        if named:
            who = f"`{r['model']}`" + (
                f", the first of its {r['runs']} runs" if r.get("runs") else ""
            )
            lines += ["", f"{who} made: " + " · ".join(named)]
    return lines


def _help_table(results: list[dict[str, Any]]) -> list[str]:
    m = results[0]["metrics"]
    judges = sorted({r["judge_model"] for r in results if r.get("judge_model")})
    lines = [
        "## Questions about Horde",
        "",
        f"{m['answers']['n']} questions about Horde itself, answered from its "
        f"documentation: {m['answerable']['n']} that it can answer, each with "
        "the buttons a good answer offers (a setting, a page, a change to "
        f"apply), and {m['unanswerable']['n']} about things Horde does not do "
        "(a good answer says so). "
        + (
            f"The judge (`{'`, `'.join(judges)}`) grades each answer by what it "
            "means, against the key alone: good, partly good or wrong, worth "
            "1, ½ and 0 points. A button that does not work (one the model made "
            "up, or wrote so that the chat page cannot read it) is one the user "
            "would press for nothing: it costs the answer every point."
            if judges
            else "No judge graded these runs, so their answers have no score."
        ),
        "",
    ]
    mine = m.get("my_data")
    if mine:
        lines += [
            f"Then {mine['n']} questions about the asker's own downloads, "
            "history, playlists and library, with Use my data on, graded the "
            "same way. Giving a video from the data that does not answer the "
            "question costs part of the point; a link to a video under another "
            "video's title costs all of it.",
            "",
        ]
    lines += _table(
        [
            "Assistant model",
            "Score",
            "Offers a button the key names",
            "Facts stated (judge)",
            "Only buttons that work",
            "Score where Horde cannot",
        ]
        + (
            [
                "Own data: score",
                "Own data: facts stated (judge)",
                "Own data: only real links",
            ]
            if mine
            else []
        )
        + [
            "Cost of 1,000 questions",
            "Seconds to first word (median)",
            "Seconds each (median)",
        ],
        [
            [
                f"`{r['model']}`",
                _score(r["metrics"]["answers"], "score"),
                _score(r["metrics"]["answerable"], "linked"),
                _score(r["metrics"]["answerable"], "facts"),
                _score(r["metrics"]["answers"], "real"),
                _score(r["metrics"]["unanswerable"], "score"),
            ]
            + (
                [
                    _score(r["metrics"].get("my_data", {}), "score"),
                    _score(r["metrics"].get("my_data", {}), "facts"),
                    _score(r["metrics"].get("my_data", {}), "real"),
                ]
                if mine
                else []
            )
            + _ask_usage_cells(r["usage"])
            for r in results
        ],
    )
    for r in results:
        lost = _help_lost(r)
        if lost:
            lines += ["", f"`{r['model']}` lost points on: " + " · ".join(lost)]
    return lines


def _help_lost(result: dict[str, Any]) -> list[str]:
    """The questions about Horde a run lost points on, each with why."""
    out = []
    for qid, record in result["questions"].items():
        if "judge" not in record:
            continue
        judged = record["judge"]
        why = []
        if judged is None:
            why.append("not graded")
        else:
            if judged["verdict"] != "right":
                said = judged.get("why")
                why.append(judged["verdict"] + (f": {said}" if said else ""))
            if record.get("error"):
                why.append("no answer")
            elif record.get("missing"):
                why.append(f"{len(record['missing'])} fact(s) not stated")
            if not record["real"]:
                why.append(
                    "a button that does not work or a video link under another title"
                )
        if why:
            out.append(f"`{qid}` ({'; '.join(why)})")
    return out


_SECTIONS = {
    "search": _search_tables,
    "summary": _summary_table,
    "tags": _tags_table,
    "chapters": _chapters_table,
    "duplicates": _duplicates_table,
    "discovery": _discovery_table,
    "categories": _categories_table,
    "ask": _ask_tables,
    "help": _help_table,
    "judge": _judge_table,
}

#: The one score that says most about each of the chat model's jobs.
_CHAT_HEADLINES = {
    "summary": ("coverage", "Summaries: facts covered"),
    "tags": ("topics", "Tags: subjects covered"),
    "chapters": ("found", "Chapters: changes of subject found"),
    "duplicates": ("right", "Duplicate check: right verdict"),
    "discovery": ("on_topic", "Recommended: searches on the subject"),
    "categories": ("filed", "Categories: videos under a category"),
}


def _chat_overview(results: list[dict[str, Any]]) -> list[str]:
    """Every job of the chat model in one table, when a run covers several."""
    kinds = [k for k in _CHAT_HEADLINES if any(r["kind"] == k for r in results)]
    if len(kinds) < 2:
        return []
    scores = {(r["kind"], r["model"]): r["metrics"] for r in results}
    models = list(dict.fromkeys(r["model"] for r in results if r["kind"] in kinds))
    rows = [
        [f"`{model}`"]
        + [
            _score(scores.get((kind, model), {}), _CHAT_HEADLINES[kind][0])
            for kind in kinds
        ]
        for model in models
    ]
    return [
        "## The chat model's jobs, side by side",
        "",
        "One score for each job; the sections below have the rest.",
        "",
        *_table(["Chat model"] + [_CHAT_HEADLINES[k][1] for k in kinds], rows),
    ]


def render(results: list[dict[str, Any]]) -> str:
    """The results as Markdown: a section per eval, its models side by side."""
    lines = _chat_overview(results)
    for kind, section in _SECTIONS.items():
        of_kind = [r for r in results if r["kind"] == kind]
        if of_kind:
            lines += ([""] if lines else []) + section(of_kind)
    return "\n".join(lines) + "\n"
