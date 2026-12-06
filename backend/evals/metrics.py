"""Scores from ranked results and summary texts. Pure: no app code, no I/O."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from .dataset import GoldenQuery, SummaryKey

#: The first page. A right answer ranked below it counts as not found.
TOP = 10

#: Openings the summary prompt forbids ("In this video…", "The creator…").
_FRAMING = re.compile(
    r"\s*(in (this|the) (archived )?video|this video|the (video|creator))\b", re.I
)


def query_record(ranked: Sequence[str], expect: Sequence[str]) -> dict[str, Any]:
    """Where each expected video landed (1 = first, ``None`` = not on the first
    page) and how many results came back."""
    first_page = list(ranked[:TOP])
    ranks = [first_page.index(i) + 1 if i in first_page else None for i in expect]
    return {"ranks": ranks, "returned": len(ranked)}


def _share(flags: Sequence[bool]) -> float:
    return round(sum(flags) / len(flags), 4)


def _found(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    firsts = [min((r for r in rec["ranks"] if r), default=None) for rec in records]
    recall = [sum(1 for r in rec["ranks"] if r) / len(rec["ranks"]) for rec in records]
    return {
        "n": len(records),
        "top1": _share([f is not None and f <= 1 for f in firsts]),
        "top3": _share([f is not None and f <= 3 for f in firsts]),
        "top10": _share([f is not None for f in firsts]),
        "mrr": round(sum(1 / f for f in firsts if f) / len(firsts), 4),
        "recall10": round(sum(recall) / len(recall), 4),
    }


def search_metrics(
    queries: Sequence[GoldenQuery], records: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, dict[str, dict[str, Any]]]:
    """``mode -> group -> scores``. Groups are the query kinds plus ``all``
    (every query with an answer); ``none`` scores how many results the queries
    without an answer got."""
    modes = list(next(iter(records.values())))
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for mode in modes:
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for query in queries:
            by_kind.setdefault(query.kind, []).append(records[query.q][mode])
        unanswerable = by_kind.pop("none", [])
        groups = {kind: _found(recs) for kind, recs in by_kind.items()}
        groups["all"] = _found([r for recs in by_kind.values() for r in recs])
        if unanswerable:
            returned = [r["returned"] for r in unanswerable]
            groups["none"] = {
                "n": len(returned),
                "returned": round(sum(returned) / len(returned), 2),
            }
        out[mode] = groups
    return out


def summary_record(
    text: str, key: SummaryKey, *, words: int, min_words: int, max_words: int
) -> dict[str, Any]:
    low = text.lower()
    missing = [
        wordings[0]
        for wordings in key.facts
        if not any(w.lower() in low for w in wordings)
    ]
    return {
        "coverage": round(1 - len(missing) / len(key.facts), 4),
        "missing": missing,
        "avoid": [w for w in key.avoid if w.lower() in low],
        "words": words,
        "length_ok": min_words <= words <= max_words,
        "opening_ok": bool(text) and not _FRAMING.match(text),
    }


def summary_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        "n": len(records),
        "coverage": round(sum(r["coverage"] for r in records) / len(records), 4),
        "clean": _share([not r["avoid"] for r in records]),
        "length_ok": _share([r["length_ok"] for r in records]),
        "opening_ok": _share([r["opening_ok"] for r in records]),
    }


#: The scores an update may not lower without being told to:
#: (label, path into ``metrics``, higher is better).
_HEADLINES: dict[str, list[tuple[str, tuple[str, ...], bool]]] = {
    "search": [
        ("search top 1", ("hybrid", "all", "top1"), True),
        ("search top 3", ("hybrid", "all", "top3"), True),
        ("search top 10", ("hybrid", "all", "top10"), True),
        ("results for no-answer queries", ("hybrid", "none", "returned"), False),
    ],
    "summary": [
        ("facts covered", ("coverage",), True),
        ("no sponsor or refuted claim", ("clean",), True),
        ("length in range", ("length_ok",), True),
        ("opens with the substance", ("opening_ok",), True),
    ],
}


def regressions(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Headline scores that are worse in ``new`` than in ``old`` (same kind)."""
    out: list[str] = []
    for label, path, higher_is_better in _HEADLINES[new["kind"]]:
        before: Any = old["metrics"]
        after: Any = new["metrics"]
        for step in path:
            before = before.get(step, {}) if isinstance(before, dict) else {}
            after = after.get(step, {}) if isinstance(after, dict) else {}
        if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
            continue
        if (after < before) if higher_is_better else (after > before):
            out.append(f"{label}: {before} → {after}")
    return out
