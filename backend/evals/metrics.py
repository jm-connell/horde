"""Scores from ranked results and from what a model wrote: summaries, Ask
answers, tags, chapters, verdicts, searches. Pure: no app code, no I/O."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

from .dataset import (
    ALL_CHANNELS,
    AskQuestion,
    ChapterPart,
    DataQuestion,
    DuplicatePair,
    GoldenQuery,
    HelpQuestion,
    InterestGroup,
    SummaryKey,
    TagKey,
    stated,
)

#: The first page. A right answer ranked below it counts as not found.
TOP = 10

#: Openings the summary prompt forbids ("In this video…", "The creator…").
_FRAMING = re.compile(
    r"\s*(in (this|the) (archived )?video|this video|the (video|creator))\b", re.I
)


#: The results a search record keeps, for a report to show what came back.
FIRST_SHOWN = 5


def query_record(ranked: Sequence[str], expect: Sequence[str]) -> dict[str, Any]:
    """Where each expected video landed (1 = first, ``None`` = not on the first
    page), how many results came back and the first few of them."""
    first_page = list(ranked[:TOP])
    ranks = [first_page.index(i) + 1 if i in first_page else None for i in expect]
    return {"ranks": ranks, "returned": len(ranked), "first": first_page[:FIRST_SHOWN]}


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


def usage(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What the model's work cost and how long it took when it was recorded,
    per record. Facts about the recording, not scores: a slower day is not a
    regression."""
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


def ask_route_ok(
    question: AskQuestion, routed: Sequence[str] | str, channels: int
) -> bool:
    """Whether the question went where it should: ``routed`` is the channels
    it was sent to, ``HORDE`` or ``VIDEO``; ``channels`` how many channels
    there are."""
    if isinstance(question.route, str) or isinstance(routed, str):
        if question.route == ALL_CHANNELS:
            return not isinstance(routed, str) and len(routed) == channels
        return routed == question.route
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
    """What an answer did that its wording can be checked for. ``cited`` and
    ``retrieved`` are the golden ids of the videos its references point at
    and of the videos whose passages the model was given; ``excerpts`` is
    what it read.

    None of it grades the answer: the judge does, by meaning
    (``ask_judged``). ``given`` tells search from the model: the share of the
    key's facts that were in what the model read (``unseen``: those that were
    not). ``avoid`` lists the trap wordings it holds, ``found`` and
    ``cited_source`` whether search found and the answer cited a video that
    holds the answer, and the rest whether it kept to the prompt's rules.

    A question about one video is answered from that video without citations:
    nothing was searched for or cited, so it has no ``found`` or
    ``cited_source``.
    """
    text = _MARKER.sub("", answer)
    words = len(text.split())
    record: dict[str, Any] = {
        "answerable": question.answerable,
        "avoid": [w for w in question.avoid if stated(w, text)],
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
        return record
    heard = [fact for fact in question.facts if fact.heard]
    if heard:
        seen = [f for f in heard if any(stated(w, excerpts) for w in f.heard)]
        record["given"] = round(len(seen) / len(heard), 4)
        record["unseen"] = [fact.says for fact in heard if fact not in seen]
    record["length_ok"] = question.detail or words <= ASK_MAX_WORDS
    if question.video is None:
        sources = set(question.sources)
        record["found"] = round(len(sources & set(retrieved)) / len(sources), 4)
        record["cited_source"] = bool(sources & set(cited))
    return record


#: What the judge's verdict on an answer is worth: an answer with the main
#: point that leaves out or gets wrong a lesser one earns half.
POINTS = {"right": 1.0, "partly": 0.5, "wrong": 0.0}


def ask_judged(
    question: AskQuestion, record: dict[str, Any], graded: dict[str, Any] | None
) -> dict[str, Any]:
    """What the judge's grading (``judge.grade``; None: it gave nothing
    readable) adds to an answer's ``record``: the grading itself, its
    ``points``, the key facts it found missing, and of the facts the model
    read (not ``unseen``), the share the answer states (``used``)."""
    out: dict[str, Any] = {"judge": graded}
    if graded is None:
        return out
    out["points"] = POINTS[graded["verdict"]]
    if not question.answerable:
        return out
    out["missing"] = [
        fact.says
        for fact, said in zip(question.facts, graded["facts"], strict=True)
        if not said
    ]
    unseen = record.get("unseen", ())
    seen = [f.says for f in question.facts if f.heard and f.says not in unseen]
    if seen:
        out["used"] = _mean([float(says not in out["missing"]) for says in seen])
    return out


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


def _score(records: Sequence[dict[str, Any]]) -> dict[str, float]:
    """The judge's score of ``records``: the mean of their ``points`` over the
    answers it gave a readable grading. Nothing when it graded none of them,
    or no judge ran."""
    points = [r["points"] for r in records if "points" in r]
    return {"score": _mean(points)} if points else {}


def ask_metrics(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The headline scores of an Ask run, from its records (``route_ok`` on
    every question; the rest on those whose answer is scored).

    ``answers``: every scored answer, and its ``score``, the judge's (see
    ``_score``): the run has none without a judge. ``answerable``: the
    questions the videos answer, with what search found. ``unanswerable``:
    those they do not. ``routing``: sent to the right place. ``style``: what
    the prompt asks of every answer. ``judged``: the judge's reading, when
    the run had one (``read``: the share of the answers it gave a grading
    for; its other scores are over those).
    """
    scored = [r for r in records if "answer" in r]
    answerable = [r for r in scored if r["answerable"]]
    unanswerable = [r for r in scored if not r["answerable"]]
    led = [r for r in scored if "lead_ok" in r]
    out: dict[str, dict[str, Any]] = {
        "routing": _group(records, right=lambda r: r["route_ok"]),
        "answers": _group(scored) | _score(scored),
        "answerable": _group(answerable) | _score(answerable),
        "unanswerable": _group(unanswerable) | _score(unanswerable),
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
    for score in ("found", "cited_source", "given", "used"):
        have = [r[score] for r in answerable if score in r]
        if have:
            out["answerable"][score] = _mean(have)
    graded = [r["judge"] for r in scored if "judge" in r]
    judged = [j for j in graded if j]
    if graded:
        # The judge's scores are over the answers it graded; ``read`` says
        # how many of the answers that is.
        out["judged"] = {"n": len(judged), "read": _share([bool(j) for j in graded])}
    stating = [j for j in judged if j["statements"]]
    citing = [j for j in judged if j["cited"]]
    keyed = [j for j in judged if j["facts"]]
    if stating:
        out["judged"]["faithful"] = _mean(
            [j["supported"] / j["statements"] for j in stating]
        )
    if citing:
        out["judged"]["citations"] = _mean([j["cited_ok"] / j["cited"] for j in citing])
    if keyed:
        out["judged"]["facts"] = _mean(
            [sum(j["facts"]) / len(j["facts"]) for j in keyed]
        )
    return out


def ask_by_type(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per kind of question: how many, and their score: the judge's for the
    answers it graded, and where it was sent (1 or 0) for a question whose
    answer is not scored."""
    kinds: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        kinds.setdefault(record["type"], []).append(record)
    out: dict[str, dict[str, Any]] = {}
    for kind, of_kind in kinds.items():
        points = [
            r["points"] if "answer" in r else float(r["route_ok"])
            for r in of_kind
            if "points" in r or "answer" not in r
        ]
        out[kind] = {"n": len(of_kind)} | ({"score": _mean(points)} if points else {})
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
    score averaged; over the answers the judge graded in every run, how many
    got the same verdict each time (``varies``: those that did not); and the
    lowest and highest run's own score, which hold the average. The questions
    shown are the first run's."""
    first = results[0]
    compared = [
        qid
        for qid in first["questions"]
        if all(run["questions"][qid].get("judge") for run in results)
    ]
    verdicts = {
        qid: {run["questions"][qid]["judge"]["verdict"] for run in results}
        for qid in compared
    }
    stability: dict[str, Any] = {}
    if compared:
        scores = [run["metrics"]["answers"]["score"] for run in results]
        stability = {
            "same": sum(1 for seen in verdicts.values() if len(seen) == 1),
            "varies": sorted(qid for qid, seen in verdicts.items() if len(seen) > 1),
            "lowest": min(scores),
            "highest": max(scores),
        }
    return first | {
        "runs": len(results),
        "metrics": _averaged([run["metrics"] for run in results]),
        "usage": _averaged([run["usage"] for run in results]),
        "stability": stability,
    }


def judge_metrics(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """How often a judge saw what a person marked on the answers with known
    flaws to Ask questions (``_agreement``), and under ``horde`` on those to
    questions about Horde and the asker's own things."""
    ask = [case for case in cases if case.get("about") != "horde"]
    horde = [case for case in cases if case.get("about") == "horde"]
    out: dict[str, Any] = _agreement(ask) if ask else {"n": 0}
    if horde:
        out["horde"] = _agreement(horde)
    return out


def _agreement(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Over every mark (``agreement``), over whole answers (``cases``), then
    per kind of mark. ``read``: the judge's reply was what was asked for."""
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


#: How many related videos are looked at: the first row of the Watch page.
RELATED = 5


def related_metrics(
    related: Mapping[str, Sequence[str]], area: Mapping[str, str]
) -> dict[str, Any]:
    """How many of each video's first related videos are on its subject
    (``area``: the subject of every video), of as many as could be."""
    sizes = Counter(area.values())
    shares = [
        sum(area[other] == area[video] for other in others[:RELATED])
        / min(RELATED, sizes[area[video]] - 1)
        for video, others in related.items()
    ]
    return {"n": len(shares), "same_subject": _mean(shares)}


def _some(
    out: dict[str, Any], records: Sequence[dict[str, Any]], *scores: str
) -> dict[str, Any]:
    """``out`` with each of ``scores`` averaged over the records that have it."""
    for score in scores:
        have = [r[score] for r in records if score in r]
        if have:
            out[score] = _mean(have)
    return out


#: The tag prompt asks for 3 to 12 tags of one to three words.
TAG_COUNT = (3, 12)
TAG_MAX_WORDS = 3


def tags_record(key: TagKey, tags: Sequence[str]) -> dict[str, Any]:
    """The checks of the tags a video was given from nothing: the share of
    its subjects some tag states (``topics``), and of the fitting tags other
    videos carry that it was given as spelled (``reused``)."""
    have = {tag.lower() for tag in tags}
    record: dict[str, Any] = {
        # Kept so that a change to the tags themselves shows.
        "tags": list(tags),
        "topics": _share(
            [any(stated(w, tag) for tag in tags for w in topic) for topic in key.topics]
        ),
        "count_ok": TAG_COUNT[0] <= len(tags) <= TAG_COUNT[1],
        "short": bool(tags) and all(len(t.split()) <= TAG_MAX_WORDS for t in tags),
    }
    if key.reuse:
        record["reused"] = _share([tag.lower() in have for tag in key.reuse])
    return record


def tags_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    out = _group(
        records,
        topics=lambda r: r["topics"],
        count_ok=lambda r: r["count_ok"],
        short=lambda r: r["short"],
    )
    return _some(out, records, "reused")


#: A chapter is at a part's start when it is within this many seconds of it:
#: the model places one on a transcript line, and a line is 12 seconds.
CHAPTER_NEAR_SEC = 15
#: The chapter prompt asks for titles of 2 to 6 words.
CHAPTER_TITLE_WORDS = 6


_Pairing = tuple[int, float, tuple[tuple[int, Mapping[str, Any]], ...]]


def _at_parts(
    starts: Sequence[float], chapters: Sequence[Mapping[str, Any]]
) -> dict[int, Mapping[str, Any]]:
    """The chapters that start at a part (within ``CHAPTER_NEAR_SEC``), by
    the part's index, one each: as many as any pairing allows, then the
    nearest. Every chapter reaches as far, so a best pairing never crosses
    (a later chapter at an earlier part) and is found in time order."""
    order = sorted(range(len(starts)), key=lambda n: starts[n])
    timed = sorted(chapters, key=lambda c: c["start_sec"])
    # best[i][j]: the first i chapters paired with the first j parts, as
    # (pairs, minus the seconds they are off by, the pairs).
    best: list[list[_Pairing]] = [
        [(0, 0.0, ())] * (len(order) + 1) for _ in range(len(timed) + 1)
    ]
    for i, chapter in enumerate(timed, 1):
        for j, n in enumerate(order, 1):
            options = [best[i - 1][j], best[i][j - 1]]
            off = abs(chapter["start_sec"] - starts[n])
            if off <= CHAPTER_NEAR_SEC:
                pairs, seconds, made = best[i - 1][j - 1]
                options.append((pairs + 1, seconds - off, (*made, (n, chapter))))
            best[i][j] = max(options, key=lambda option: option[:2])
    return dict(best[-1][-1][2])


def chapters_record(
    parts: Sequence[tuple[float, ChapterPart]],
    chapters: Sequence[Mapping[str, Any]],
    *,
    limit: int,
) -> dict[str, Any]:
    """The checks of a video's chapters against its known parts (each with
    the second it starts at). ``limit``: the most chapters Horde allows a
    video of its length.

    ``found``: the changes of subject that got a chapter, of as many as the
    limit leaves room for. ``precise``: the chapters after the first that
    start where a part does (a chapter anywhere else splits a subject).
    ``titled``: of those, the ones whose title names their part.
    """
    later = [c for c in chapters if c["start_sec"] > 0]
    at = _at_parts([start for start, _part in parts], later)
    main = [n for n, (_start, part) in enumerate(parts) if part.main]
    record: dict[str, Any] = {
        # Kept so that a change to the chapters themselves shows.
        "chapters": [[c["start_sec"], c["title"]] for c in chapters],
        "made": len(chapters) >= 2,
        "found": round(
            min(1.0, sum(n in at for n in main) / min(len(main), limit - 1)), 4
        ),
        "titles_ok": bool(chapters)
        and all(len(str(c["title"]).split()) <= CHAPTER_TITLE_WORDS for c in chapters),
    }
    if later:
        record["precise"] = round(len(at) / len(later), 4)
    if at:
        record["titled"] = _share(
            [
                any(stated(w, str(chapter["title"])) for w in parts[n][1].about)
                for n, chapter in at.items()
            ]
        )
    return record


def chapters_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    out = _group(
        records,
        made=lambda r: r["made"],
        found=lambda r: r["found"],
        titles_ok=lambda r: r["titles_ok"],
    )
    return _some(out, records, "precise", "titled")


def duplicates_metrics(
    pairs: Sequence[DuplicatePair], records: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    """``right``: a verdict a person would accept. ``caught``: the true
    duplicates called the same. ``false_same``: two different videos called
    the same, the mistake that gets one deleted. ``read``: gave a verdict."""
    out = _group(
        list(records.values()),
        right=lambda r: r["right"],
        read=lambda r: r["verdict"] is not None,
    )
    same = [records[p.id] for p in pairs if p.verdict == ("same",)]
    apart = [records[p.id] for p in pairs if "same" not in p.verdict]
    if same:
        out["caught"] = _share([r["verdict"] == "same" for r in same])
    if apart:
        out["false_same"] = _share([r["verdict"] == "same" for r in apart])
    return out


#: Recommended asks for two searches for each group.
DISCOVERY_QUERIES = 2


def discovery_record(
    group: InterestGroup,
    queries: Sequence[str],
    name: str | None,
    channels: Sequence[str],
) -> dict[str, Any]:
    """The checks of the searches and the name a model wrote for a group of
    watched videos (``channels``: who made them)."""
    return {
        "queries": list(queries),
        "name": name,
        "enough": len(queries) >= DISCOVERY_QUERIES,
        "on_topic": _share([any(stated(w, q) for w in group.topic) for q in queries])
        if queries
        else 0.0,
        "named": name is not None and any(stated(w, name) for w in group.name),
        "no_channel": not any(stated(c, q) for q in queries for c in channels),
    }


def discovery_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return _group(
        records,
        enough=lambda r: r["enough"],
        on_topic=lambda r: r["on_topic"],
        named=lambda r: r["named"],
        no_channel=lambda r: r["no_channel"],
    )


def categories_metrics(
    filed: Mapping[str, Sequence[str]], area: Mapping[str, str]
) -> dict[str, Any]:
    """How well invented categories follow the library's subjects. ``filed``:
    the videos under each category; ``area``: the subject of every video.

    ``filed``: the videos under some category. ``pure``: the videos that
    share their category's commonest subject (of two equally common ones, the
    subject of the better match: videos are listed best first). ``subjects``:
    the subjects that are the commonest of some category.
    """
    top = [
        Counter(area[v] for v in videos).most_common(1)[0]
        for videos in filed.values()
        if videos
    ]
    placed = sum(len(videos) for videos in filed.values())
    return {
        "n": len(area),
        "categories": len(filed),
        "filed": round(len({v for vs in filed.values() for v in vs}) / len(area), 4),
        "pure": round(sum(count for _subject, count in top) / placed, 4)
        if placed
        else 0.0,
        "subjects": round(
            len({subject for subject, _count in top}) / len(set(area.values())), 4
        ),
    }


def categories_runs(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Several refreshes by one model as one result: every score averaged,
    with the fewest and the most videos filed (one request decides them all,
    and a model does not make the same categories twice). The categories
    listed are the first run's."""
    filed = [run["metrics"]["filed"] for run in results]
    return results[0] | {
        "runs": len(results),
        "metrics": _averaged([run["metrics"] for run in results]),
        "usage": _averaged([run["usage"] for run in results]),
        "filed_range": [min(filed), max(filed)],
    }


#: A button in an answer about Horde, read the way the chat page reads it
#: (``frontend/src/components/helpTokens.ts``): what follows the kind is
#: trimmed, an id is letters, digits, ``_`` and ``-``, and a change needs a
#: value.
_TOKEN = re.compile(r"\[\[(page|setting|set):((?:(?!\]\])[^\n]){1,1000})\]\]")
_TOKEN_ID = re.compile(r"[A-Za-z0-9_-]{1,60}")
_SWITCH = {
    **dict.fromkeys(("true", "on", "yes", "enabled", "1"), "true"),
    **dict.fromkeys(("false", "off", "no", "disabled", "0"), "false"),
}


def help_tokens(answer: str) -> list[str]:
    """The buttons an answer about Horde offers, each as ``page:ID``,
    ``setting:ID`` or ``set:ID=VALUE``. One the chat page cannot read (it
    shows the brackets instead of a button) is kept as written."""
    return [_token(kind, body) for kind, body in _TOKEN.findall(answer)]


def _token(kind: str, body: str) -> str:
    body = body.strip()
    ident, _, value = (part.strip() for part in body.partition("="))
    if kind == "set" and _TOKEN_ID.fullmatch(ident) and value:
        return f"set:{ident}={value}"
    if kind != "set" and _TOKEN_ID.fullmatch(body):
        return f"{kind}:{body}"
    return f"[[{kind}:{body}]]"


def help_canonical(
    answer: str, known: Mapping[str, str], switches: Collection[str]
) -> str:
    """``answer`` with each button it offers written the way an answer key
    writes it (a setting by its id, its value in lower case as the chat page
    reads it in any case, and for a setting in ``switches``, ``set:ID`` of
    the on-or-off ones, its value as ``true`` or ``false``), so the judge
    reads it as the key would. One that does not exist, or that the chat
    page cannot read, stays as written."""

    def written(match: re.Match[str]) -> str:
        token = _token(match.group(1), match.group(2))
        button = known.get(help_button(token))
        if token.startswith("[[") or button is None:
            return match.group(0)
        value = token.partition("=")[2].lower()
        if button in switches:
            value = _SWITCH.get(value, value)
        return f"[[{button}={value}]]" if value else f"[[{button}]]"

    return _TOKEN.sub(written, answer)


def help_button(token: str) -> str:
    """A button's kind and id as the chat page looks them up: a page by its
    id, a setting by its id or storage key in any casing or punctuation
    (models write ``autoplayRelated`` for ``autoplay-related``)."""
    kind, _, rest = token.partition(":")
    ident = rest.partition("=")[0]
    if kind != "page":
        ident = re.sub(r"[^a-z0-9]", "", ident.lower())
    return f"{kind}:{ident}"


def _same_button(token: str, link: str, known: Mapping[str, str]) -> bool:
    """Whether ``token`` is the button the key's ``link`` names: the same
    page or setting, and the key's value when it gives one."""
    if known.get(help_button(token)) != link.partition("=")[0]:
        return False
    wanted = link.partition("=")[2].lower()
    value = token.partition("=")[2].lower()
    return not wanted or _SWITCH.get(value, value) == _SWITCH.get(wanted, wanted)


def help_record(
    question: HelpQuestion, answer: str, known: Mapping[str, str]
) -> dict[str, Any]:
    """What an answer about Horde did that can be checked without reading it:
    the buttons it offers (``tokens``), and whether every one exists and can
    be read (``real``). ``known`` maps every button that exists, as
    ``help_button`` writes it, to the ``page:ID``, ``setting:ID`` or (for a
    setting the chat may change) ``set:ID`` it is. For a question Horde can
    answer whose key names buttons, ``linked``: it offers one of them. The
    judge grades it (``help_judged``).
    """
    tokens = help_tokens(answer)
    record: dict[str, Any] = {
        "answer": answer,
        "tokens": tokens,
        "real": all(help_button(t) in known for t in tokens),
        "words": len(answer.split()),
        "answerable": question.answerable,
    }
    if question.answerable and question.links:
        record["linked"] = any(
            _same_button(t, link, known) for t in tokens for link in question.links
        )
    return record


def help_judged(
    question: HelpQuestion | DataQuestion,
    record: dict[str, Any],
    graded: dict[str, Any] | None,
) -> dict[str, Any]:
    """What the judge's grading (``judge.grade_horde``; None: it gave nothing
    readable) adds to the ``record`` of an answer about Horde or the asker's
    own things: the grading, the key facts it found missing, and the answer's
    ``points``: its verdict's, but none for an answer with a button that does
    not work or a video link under another video's title (``real``), which
    the user would press for nothing."""
    if graded is None:
        return {"judge": None}
    return {
        "judge": graded,
        "missing": [
            fact
            for fact, said in zip(question.facts, graded["facts"], strict=True)
            if not said
        ],
        "points": POINTS[graded["verdict"]] if record["real"] else 0.0,
    }


_VIDEO_TOKEN = re.compile(r"\[\[video:((?:(?!\]\])[^\n]){1,1000})\]\]")
_TITLE_WORD = re.compile(r"[a-z0-9]+")


def video_links(answer: str) -> list[tuple[int | None, str]]:
    """The library videos an answer links, as the chat page reads
    ``[[video:ID|Title]]``: the id (None when it is not one) and the label."""
    links: list[tuple[int | None, str]] = []
    for body in _VIDEO_TOKEN.findall(answer):
        number, _, label = body.strip().partition("|")
        digits = number.strip().removeprefix("#")
        video_id = int(digits) if digits.isdigit() and int(digits) > 0 else None
        links.append((video_id, label.strip()))
    return links


def _links_its_video(
    video_id: int | None, label: str, titles: Mapping[int, str]
) -> bool:
    """A link goes where its label says: to a library video whose title holds
    every word of the label (a label may shorten the title)."""
    if video_id is None or video_id not in titles:
        return False
    said = set(_TITLE_WORD.findall(label.lower()))
    return said <= set(_TITLE_WORD.findall(titles[video_id].lower()))


def data_record(
    question: DataQuestion,
    answer: str,
    known: Mapping[str, str],
    titles: Mapping[int, str],
) -> dict[str, Any]:
    """What an answer about the asker's own things did that can be checked
    without reading it: ``real`` when every button it offers exists
    (``help_record``) and it links each video it links under that video's own
    title. ``titles``: the library's titles by row id. The judge grades it
    (``help_judged``)."""
    tokens = help_tokens(answer)
    links = video_links(answer)
    real = all(help_button(t) in known for t in tokens) and all(
        _links_its_video(video_id, label, titles) for video_id, label in links
    )
    return {
        "answer": answer,
        "tokens": tokens,
        "videos": [video_id for video_id, _ in links],
        "real": real,
        "words": len(answer.split()),
        "data": True,
    }


def _facts(records: Sequence[dict[str, Any]]) -> dict[str, float]:
    """The share of the key's facts the judge found stated, per answer it
    graded that has key facts."""
    keyed = [r["judge"]["facts"] for r in records if r.get("judge")]
    shares = [sum(facts) / len(facts) for facts in keyed if facts]
    return {"facts": _mean(shares)} if shares else {}


def help_metrics(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The scores of a run of the questions about Horde and about the asker's
    own things (``my_data``): the judge's ``score`` (``_score``), and what
    was checked without it: ``real`` (no made-up button or video link) and,
    where Horde can answer, ``linked`` (a button the key names). ``overall``:
    the judge's score over every answer, the one Compare models shows.
    ``judged``: how many answers the judge gave a grading for, when the run
    had one."""
    horde = [r for r in records if not r.get("data")]
    answerable = [r for r in horde if r["answerable"]]
    unanswerable = [r for r in horde if not r["answerable"]]
    linkable = [r["linked"] for r in answerable if "linked" in r]
    metrics: dict[str, dict[str, Any]] = {
        "answers": _group(horde, real=lambda r: r["real"]) | _score(horde),
        "answerable": _group(answerable)
        | ({"linked": _share(linkable)} if linkable else {})
        | _score(answerable)
        | _facts(answerable),
        "unanswerable": _group(unanswerable) | _score(unanswerable),
    }
    mine = [r for r in records if r.get("data")]
    if mine:
        metrics["my_data"] = (
            _group(mine, real=lambda r: r["real"]) | _score(mine) | _facts(mine)
        )
    metrics["overall"] = _group(records) | _score(records)
    graded = [r["judge"] for r in records if "judge" in r]
    if graded:
        metrics["judged"] = {
            "n": sum(1 for j in graded if j),
            "read": _share([bool(j) for j in graded]),
        }
    return metrics


#: Scores that are better when lower; every other score is better when higher.
_LOWER_IS_BETTER = {"returned", "false_same"}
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
