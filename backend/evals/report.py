"""Baselines on disk, what differs between two runs, and the report tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
        f"its thresholds). The last column is the average number of results "
        f"for {unanswerable} queries that nothing in the library answers.",
        "",
    ]
    rows = []
    off = first["keyword"]
    rows.append(
        ["AI off (keywords only)", "", "", "", ""]
        + [_pct(off["all"][k]) for k in ("top1", "top3", "top10")]
        + [str(off.get("none", {}).get("returned", ""))]
    )
    for result in results:
        m = result["metrics"]
        rows.append(
            [f"`{result['model']}`", str(result["dim"])]
            + [_pct(m["semantic"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [_pct(m["hybrid"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [str(m["hybrid"].get("none", {}).get("returned", ""))]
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
    return [cost, str(usage["median_seconds"])]


def _score(group: dict[str, Any], key: str) -> str:
    return _pct(group[key]) if key in group else ""


def _ask_usage_cells(usage: dict[str, Any]) -> list[str]:
    cost = f"${usage['usd_per_1000']:.2f}" if usage["usd_per_1000"] else ""
    return [cost, str(usage["median_first_seconds"]), str(usage["median_seconds"])]


def _ask_tables(results: list[dict[str, Any]]) -> list[str]:
    m = results[0]["metrics"]
    judges = sorted({r["judge_model"] for r in results if r.get("judge_model")})
    lines = [
        "## Ask quality",
        "",
        f"{int(m['routing']['n'])} questions of different kinds, sent through "
        f"Ask's own routing, search and answering. {int(m['answers']['n'])} are "
        f"for channels and have an answer key: {int(m['answerable']['n'])} that "
        f"the videos answer and {int(m['unanswerable']['n'])} that they do not "
        "(the right answer says so). *Right* by the exact checks is strict: "
        "every fact of the key in a wording the key knows, a citation of a "
        "video that holds the answer, no trap wording (the sponsor, an "
        "instruction planted in the captions, the specs of a product with a "
        "similar name)."
        + (
            f" The judge (`{'`, `'.join(judges)}`) reads meaning instead: its "
            "verdict, whether each statement is in the videos the model was "
            "given, and whether each citation points at one that says it."
            if judges
            else ""
        ),
        "",
    ]
    lines += _table(
        [
            "Assistant model",
            "Right (exact checks)",
            "Right (judge)",
            "Not wrong (judge)",
            "Facts stated",
            "Says so when the videos lack it",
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
                _score(r["metrics"]["answers"], "right"),
                _score(r["metrics"].get("judged", {}), "right"),
                _score(r["metrics"].get("judged", {}), "not_wrong"),
                _score(r["metrics"]["answerable"], "facts"),
                _score(r["metrics"]["unanswerable"], "abstained"),
                _score(r["metrics"]["routing"], "right"),
                _score(r["metrics"].get("judged", {}), "faithful"),
                _score(r["metrics"].get("judged", {}), "citations"),
            ]
            + _ask_usage_cells(r["usage"])
            for r in results
        ],
    )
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
        "to, and for the stronger ones the words searched for).",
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
                _score(r["metrics"]["answerable"], "facts"),
            ]
            for r in results
        ],
    )
    sampled = [r for r in results if r.get("runs")]
    if sampled:
        lines += [
            "",
            "### How much the score moves between runs",
            "",
            "A model does not answer the same way twice. Each question was "
            "asked several times; the scores above are averages.",
            "",
        ]
        rows = []
        for r in sampled:
            for by, label in (("exact", "exact checks"), ("judged", "judge")):
                s = r["stability"].get(by)
                if s:
                    rows.append(
                        [
                            f"`{r['model']}`",
                            label,
                            str(r["runs"]),
                            f"{_pct(s['lowest'])} to {_pct(s['highest'])}",
                            str(s["always"]),
                            str(len(s["sometimes"])),
                            str(len(s["never"])),
                        ]
                    )
        lines += _table(
            [
                "Assistant model",
                "Right by",
                "Runs",
                "Right, lowest to highest run",
                "Right every time",
                "Right sometimes",
                "Never right",
            ],
            rows,
        )
    kinds = list(results[0]["by_type"])
    lines += [
        "",
        "### Right answers by kind of question",
        "",
        "By the exact checks"
        + (", then by the judge in brackets" if judges else "")
        + ". For *not-a-channel*: sent to Horde, not to a channel.",
        "",
    ]
    lines += _table(
        ["Kind", "Questions"] + [f"`{r['model']}`" for r in results],
        [
            [kind, str(results[0]["by_type"][kind]["n"])]
            + [_type_cell(r["by_type"].get(kind, {})) for r in results]
            for kind in kinds
        ],
    )
    for r in results:
        wrong = _wrong(r)
        if wrong:
            lines += ["", f"`{r['model']}` got wrong: " + " · ".join(wrong)]
    return lines


def _type_cell(group: dict[str, Any]) -> str:
    if not group:
        return ""
    cell = str(group["right"])
    return cell + (f" ({group['judged_right']})" if "judged_right" in group else "")


def _wrong(result: dict[str, Any]) -> list[str]:
    """The questions a run got wrong, each with what the checks and the judge
    held against it."""
    out = []
    for qid, record in result["questions"].items():
        why = []
        if not record["route_ok"]:
            sent = record["routed"]
            why.append(
                "sent to " + (sent if isinstance(sent, str) else ", ".join(sent))
            )
        if "right" in record:
            if record.get("error"):
                why.append("no answer")
            elif record.get("missing"):
                unseen = set(record["missing"]) & set(record.get("unseen", ()))
                why.append(
                    f"{len(record['missing'])} fact(s) not stated"
                    + (f", {len(unseen)} never given to it" if unseen else "")
                )
            if record["avoid"]:
                why.append("trap: " + ", ".join(record["avoid"]))
            if "coverage" in record and not record["cited_source"]:
                why.append("no citation of a right video")
            if "coverage" not in record and not record["declined"]:
                why.append("did not say the videos lack it")
            judged = record.get("judge")
            if judged and judged["verdict"] != "right":
                why.append(f"judge: {judged['verdict']}")
        if why:
            out.append(f"`{qid}` ({'; '.join(why)})")
    return out


def _judge_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    lines = [
        "## Judge agreement",
        "",
        f"{n} answers to Ask questions with known flaws (an invented detail, a "
        "citation of the wrong video, the sponsor reported as advice, an "
        "answer from outside the videos, a right answer in other words), each "
        "marked by a person. A judge is as good as the share of those marks "
        "it gives itself.",
        "",
    ]
    return lines + _table(
        [
            "Judge model",
            "Marks it agrees with",
            "Answers graded all right",
            "Verdict",
            "Declines",
            "Unsupported statement",
            "Wrong citation",
            "Facts stated",
            "Readable replies",
            "Cost of 1,000 gradings",
            "Seconds each (median)",
        ],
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
            + _usage_cells(r["usage"])
            for r in results
        ],
    )


_SECTIONS = {
    "search": _search_tables,
    "summary": _summary_table,
    "ask": _ask_tables,
    "judge": _judge_table,
}


def render(results: list[dict[str, Any]]) -> str:
    """The results as Markdown: a section per eval, its models side by side."""
    lines: list[str] = []
    for kind, section in _SECTIONS.items():
        of_kind = [r for r in results if r["kind"] == kind]
        if of_kind:
            lines += ([""] if lines else []) + section(of_kind)
    return "\n".join(lines) + "\n"
