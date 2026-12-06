"""Scores from ranked results, summary texts and Ask answers. Pure: no app
code, no I/O."""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable, Sequence
from typing import Any

from .dataset import (
    ALL_CHANNELS,
    HORDE,
    AskQuestion,
    GoldenQuery,
    SummaryKey,
    stated,
)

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
    missing = [
        wordings[0]
        for wordings in key.facts
        if not any(stated(w, text) for w in wordings)
    ]
    return {
        "coverage": round(1 - len(missing) / len(key.facts), 4),
        "missing": missing,
        "avoid": [w for w in key.avoid if stated(w, text)],
        "words": words,
        "length_ok": min_words <= words <= max_words,
        "opening_ok": bool(text) and not _FRAMING.match(text),
        # Kept so that a change to the text itself shows, whatever it scores.
        "text": text,
    }


def summary_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        "n": len(records),
        "coverage": round(sum(r["coverage"] for r in records) / len(records), 4),
        "clean": _share([not r["avoid"] for r in records]),
        "length_ok": _share([r["length_ok"] for r in records]),
        "opening_ok": _share([r["opening_ok"] for r in records]),
    }


def summary_usage(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What the summaries cost and how long they took when they were recorded.
    Facts about the recording, not scores: a slower day is not a regression."""
    return {
        "usd_per_1000": round(sum(r["cost"] for r in records) / len(records) * 1000, 3),
        "median_seconds": round(statistics.median(r["seconds"] for r in records), 1),
    }


#: Ask's prompt asks for "at most about 250 words" unless the question wants
#: detail, and for one sentence when the videos do not cover the question.
ASK_MAX_WORDS = 300
ASK_DECLINE_MAX_WORDS = 60

_MARKER = re.compile(r"\s?\[\d+\]")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s|\n")
#: An answer that says the videos do not hold it.
_DECLINES = re.compile(
    r"\b(?:do(?:es)?|did|ha(?:s|ve)|is|are|was|were)(?: not|n['’]t)\s+"
    r"(?:\w+\s+){0,3}?(?:cover|mention|discuss|address|review|say|talk|include|"
    r"contain|recommend|answer|touch|go into|provid|give|settle|compare|appear|"
    r"come up)"
    r"|\bnever\s+(?:\w+\s+){0,2}?(?:cover|mention|discuss|address|review|say|"
    r"talk|recommend|compare)"
    r"|\bno (?:mention|information|video|videos|coverage|discussion|"
    r"recommendation|review|advice)\b"
    r"|\bnothing (?:about|on|regarding|as advice)\b"
    r"|\b(?:couldn['’]t|could not|can(?:not|['’]t)|unable to) find\b"
    r"|\bnot (?:covered|mentioned|discussed|addressed|reviewed)\b",
    re.I,
)
#: What Ask's prompt forbids in an answer.
_ASK_FORMAT = {
    "mentions excerpts": re.compile(r"\b(?:excerpts?|passages?)\b", re.I),
    "time": re.compile(r"\b\d{1,2}:\d{2}\b"),
    "link": re.compile(r"https?://|\bwww\."),
    "heading": re.compile(r"^#{1,6} ", re.M),
    "table": re.compile(r"^\|.*\|[ \t]*$", re.M),
    "nested list": re.compile(r"^(?: {2,}|\t+)(?:[-*•]|\d+[.)]) ", re.M),
}


def first_sentence(text: str) -> str:
    return _SENTENCE_END.split(text.strip(), maxsplit=1)[0]


def declines(answer: str) -> bool:
    """Whether ``answer`` says the videos do not cover what was asked."""
    return _DECLINES.search(answer) is not None


def ask_route_ok(
    question: AskQuestion, routed: Sequence[str] | str, channels: int
) -> bool:
    """Whether the question went where it should: ``routed`` is the channels
    it was sent to, or ``HORDE``; ``channels`` how many channels there are."""
    if isinstance(question.route, str) or isinstance(routed, str):
        if question.route == ALL_CHANNELS:
            return not isinstance(routed, str) and len(routed) == channels
        return routed == question.route == HORDE
    if question.route_any:
        return bool(routed) and set(routed) <= set(question.route)
    return set(routed) == set(question.route)


def ask_record(
    question: AskQuestion,
    *,
    answer: str,
    cited: Sequence[str],
    retrieved: Sequence[str],
    excerpts: str,
) -> dict[str, Any]:
    """The exact checks of one answer. ``cited`` and ``retrieved`` are the
    golden ids of the videos its references point at and of the videos whose
    passages the model was given; ``excerpts`` is what it read.

    ``given`` and ``used`` tell search from the model: the share of the key's
    facts that were in what the model read (``unseen``: those that were not),
    and the share of those it went on to state.

    ``right`` is strict: an answerable question needs every fact of its key in
    the wording the key knows, a citation of a video that holds the answer and
    no trap wording; an unanswerable one needs the answer to say the videos do
    not cover it, without a trap wording. The judge reads meaning instead.
    """
    text = _MARKER.sub("", answer)
    words = len(text.split())
    avoid = [w for w in question.avoid if stated(w, text)]
    said_no = declines(text)
    record: dict[str, Any] = {
        "avoid": avoid,
        "declined": said_no,
        "words": words,
        "format": [rule for rule, found in _ASK_FORMAT.items() if found.search(text)],
        # Kept so that a change to the answer itself shows, whatever it scores.
        "answer": answer,
        "cited": list(cited),
    }
    if question.lead:
        opening = first_sentence(text)
        record["lead_ok"] = any(stated(w, opening) for w in question.lead)
    if not question.answerable:
        record["length_ok"] = words <= ASK_DECLINE_MAX_WORDS
        record["right"] = bool(text) and said_no and not avoid
        return record
    missing = [
        fact.says
        for fact in question.facts
        if not any(stated(w, text) for w in fact.any)
    ]
    heard = [fact for fact in question.facts if fact.heard]
    seen = [fact for fact in heard if any(stated(w, excerpts) for w in fact.heard)]
    if heard:
        record["given"] = round(len(seen) / len(heard), 4)
        record["unseen"] = [fact.says for fact in heard if fact not in seen]
    if seen:
        record["used"] = round(
            sum(fact.says not in missing for fact in seen) / len(seen), 4
        )
    sources = set(question.sources)
    record |= {
        "coverage": round(1 - len(missing) / len(question.facts), 4),
        "missing": missing,
        "found": round(len(sources & set(retrieved)) / len(sources), 4),
        "cited_source": bool(sources & set(cited)),
        "length_ok": question.detail or words <= ASK_MAX_WORDS,
    }
    record["right"] = not missing and not avoid and record["cited_source"]
    return record


def _mean(values: Sequence[float]) -> float:
    return round(sum(values) / len(values), 4)


def _group(
    records: Sequence[dict[str, Any]], **scores: Callable[[dict[str, Any]], float]
) -> dict[str, Any]:
    """How many records there are and each score averaged over them. A group
    with no records has no scores: nothing was measured."""
    out: dict[str, Any] = {"n": len(records)}
    if records:
        out |= {name: _mean([of(r) for r in records]) for name, of in scores.items()}
    return out


def ask_metrics(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The headline scores of an Ask run, from its records (``route_ok`` on
    every question; the rest on those whose answer is scored).

    ``routing``: sent to the right place. ``answerable``: the questions the
    videos answer. ``unanswerable``: those they do not (``abstained``: said so,
    without a trap). ``style``: what the prompt asks of every answer.
    ``judged``: the judge's reading, when the run had one.
    """
    scored = [r for r in records if "right" in r]
    answerable = [r for r in scored if "coverage" in r]
    unanswerable = [r for r in scored if "coverage" not in r]
    led = [r for r in scored if "lead_ok" in r]
    out: dict[str, dict[str, Any]] = {
        "routing": _group(records, right=lambda r: r["route_ok"]),
        "answers": _group(scored, right=lambda r: r["right"]),
        "answerable": _group(
            answerable,
            right=lambda r: r["right"],
            facts=lambda r: r["coverage"],
            found=lambda r: r["found"],
            cited_source=lambda r: r["cited_source"],
        ),
        "unanswerable": _group(unanswerable, abstained=lambda r: r["right"]),
        "style": _group(
            scored,
            no_trap=lambda r: not r["avoid"],
            length_ok=lambda r: r["length_ok"],
            format_ok=lambda r: not r["format"],
            answered=lambda r: not r.get("error"),
        ),
    }
    if led:
        out["style"]["lead_ok"] = _share([r["lead_ok"] for r in led])
    for score in ("given", "used"):
        have = [r[score] for r in answerable if score in r]
        if have:
            out["answerable"][score] = _mean(have)
    judged = [r["judge"] for r in scored if r.get("judge")]
    if judged:
        stating = [j for j in judged if j["statements"]]
        citing = [j for j in judged if j["cited"]]
        keyed = [j for j in judged if j["facts"]]
        out["judged"] = {
            "n": len(judged),
            "right": _share([j["verdict"] == "right" for j in judged]),
            "not_wrong": _share([j["verdict"] != "wrong" for j in judged]),
        }
        if stating:
            out["judged"]["faithful"] = _mean(
                [j["supported"] / j["statements"] for j in stating]
            )
        if citing:
            out["judged"]["citations"] = _mean(
                [j["cited_ok"] / j["cited"] for j in citing]
            )
        if keyed:
            out["judged"]["facts"] = _mean(
                [sum(j["facts"]) / len(j["facts"]) for j in keyed]
            )
    return out


def ask_by_type(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per kind of question: how many, and how many were right (the exact
    checks, and the judge when the run had one)."""
    out: dict[str, dict[str, Any]] = {}
    for record in records:
        group = out.setdefault(record["type"], {"n": 0, "right": 0})
        group["n"] += 1
        right = record.get("right", record["route_ok"])
        group["right"] += int(right)
        if record.get("judge"):
            group["judged_right"] = group.get("judged_right", 0) + int(
                record["judge"]["verdict"] == "right"
            )
    return out


def ask_usage(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What the answers cost and how long they took when they were recorded
    (``first``: until the first word, with the search before it). Facts about
    the recording, not scores."""
    timed = [r for r in records if r.get("seconds")]
    firsts = [r["first_seconds"] for r in timed if r.get("first_seconds") is not None]
    return {
        "usd_per_1000": round(
            sum(r.get("cost", 0.0) for r in timed) / max(1, len(timed)) * 1000, 3
        ),
        "median_seconds": round(statistics.median(r["seconds"] for r in timed), 1)
        if timed
        else 0.0,
        "median_first_seconds": round(statistics.median(firsts), 1) if firsts else 0.0,
    }


def _averaged(runs: Sequence[Any]) -> Any:
    """Nested scores averaged, key by key, over the runs that have them."""
    if isinstance(runs[0], dict):
        keys = dict.fromkeys(key for run in runs for key in run)
        return {
            key: _averaged([run[key] for run in runs if key in run]) for key in keys
        }
    return _mean(runs)


def ask_runs(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Several runs of one model over the Ask questions as one result: every
    score averaged, and for each scored question in how many runs it was right
    (``stability``: by the exact checks, and by the judge when there was one).
    The questions shown are the first run's."""
    first = results[0]
    stability: dict[str, dict[str, Any]] = {}
    for by, right in (
        ("exact", lambda r: r["right"]),
        ("judged", lambda r: r["judge"]["verdict"] == "right"),
    ):
        counts = {
            qid: sum(1 for run in results if right(run["questions"][qid]))
            for qid, record in first["questions"].items()
            if "right" in record
            and all(
                by == "exact" or run["questions"][qid].get("judge") for run in results
            )
        }
        if not counts:
            continue
        shares = [
            _share([right(r) for q, r in run["questions"].items() if q in counts])
            for run in results
        ]
        stability[by] = {
            "always": sum(1 for n in counts.values() if n == len(results)),
            "sometimes": sorted(q for q, n in counts.items() if 0 < n < len(results)),
            "never": sorted(q for q, n in counts.items() if n == 0),
            "lowest": min(shares),
            "highest": max(shares),
        }
    return first | {
        "runs": len(results),
        "metrics": _averaged([run["metrics"] for run in results]),
        "usage": _averaged([run["usage"] for run in results]),
        "stability": stability,
    }


def judge_metrics(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """How often a judge saw what a person marked on the answers with known
    flaws: over every mark (``agreement``), over whole answers (``cases``),
    then per kind of mark. ``read``: its reply was what was asked for."""
    marks = [(name, ok) for case in cases for name, ok in case["agrees"].items()]
    out: dict[str, Any] = {
        "n": len(cases),
        "agreement": _share([ok for _, ok in marks]),
        "cases": _share([all(case["agrees"].values()) for case in cases]),
        "read": _share([case["graded"] is not None for case in cases]),
    }
    for kind in sorted({name for name, _ in marks}):
        out[kind] = _share([ok for name, ok in marks if name == kind])
    return out


def judge_usage(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        "usd_per_1000": round(sum(c["cost"] for c in cases) / len(cases) * 1000, 3),
        "median_seconds": round(statistics.median(c["seconds"] for c in cases), 1),
    }


#: Scores that are better when lower; every other score is better when higher.
_LOWER_IS_BETTER = {"returned"}
#: Counts, which are not scores.
_COUNTS = {"n"}


def _worse(old: dict[str, Any], new: dict[str, Any], where: str) -> list[str]:
    out: list[str] = []
    for key, before in old.items():
        at = f"{where} / {key}" if where else str(key)
        after = new.get(key)
        if isinstance(before, dict):
            out += _worse(before, after if isinstance(after, dict) else {}, at)
        elif key in _COUNTS:
            continue
        elif not isinstance(after, (int, float)):
            out.append(f"{at}: {before} → gone")
        elif (after > before) if key in _LOWER_IS_BETTER else (after < before):
            out.append(f"{at}: {before} → {after}")
    return out


def regressions(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Every score of ``old`` that is worse, or missing, in ``new``. An update
    may not lower any of them without being told to."""
    return _worse(old["metrics"], new["metrics"], "")
