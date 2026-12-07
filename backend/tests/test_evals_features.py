"""The evals of Horde's other AI features (``evals/features.py``, and the
one-video and Horde questions of ``evals/ask.py``): their answer keys, their
scoring, and whole runs against a scripted model."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from app.services.ai import help_catalog, help_data
from evals import __main__ as cli
from evals import ask, dataset, features, harness, judge, metrics, report, tasks
from evals.cassette import Deck
from evals.dataset import (
    VIDEO,
    AskQuestion,
    ChapterPart,
    DataQuestion,
    DuplicatePair,
    Fact,
    HelpQuestion,
    InterestGroup,
    Listing,
    TagKey,
)
from evals.harness import Setup

BASE_URL = "http://provider.test/v1"


# -- scoring --------------------------------------------------------------------


def test_tags_are_scored_on_subjects_and_on_reusing_the_library_s():
    key = TagKey(
        video="v",
        topics=(("vpn", "wireguard"), ("network*", "homelab")),
        reuse=("homelab", "Self-hosted"),
    )

    record = metrics.tags_record(key, ["WireGuard", "Home Networking", "self-hosted"])

    assert record == {
        "tags": ["WireGuard", "Home Networking", "self-hosted"],
        # "Networking" states ``network*``; one tag per subject is enough.
        "topics": 1.0,
        "count_ok": True,
        "short": True,
        # As spelled, in any case: "homelab" is missing, "Self-hosted" is there.
        "reused": 0.5,
    }
    # No tags at all: nothing covered, and not "short" by having none.
    empty = metrics.tags_record(key, [])
    assert (empty["topics"], empty["count_ok"], empty["short"]) == (0.0, False, False)
    long = metrics.tags_record(TagKey("v", (("vpn",),)), ["a b c d", "vpn", "x"])
    assert not long["short"] and "reused" not in long


def _part(*about: str, main: bool = True) -> ChapterPart:
    return ChapterPart(word=0, about=about, main=main)


def _chapters(*starts_and_titles: tuple[float, str]) -> list[dict]:
    return [{"start_sec": s, "title": t} for s, t in starts_and_titles]


def test_chapters_are_scored_against_the_known_parts():
    parts = [
        (60.0, _part("sponsor*", main=False)),
        (120.0, _part("caffeine")),
        (300.0, _part("book")),
        (480.0, _part("walk*")),
    ]
    chapters = _chapters(
        (0.0, "Fixing the wake time"),
        (132.0, "Caffeine after noon"),
        (200.0, "A stray break"),
        (294.0, "The listener question"),
    )

    record = metrics.chapters_record(parts, chapters, limit=6)

    assert record == {
        "chapters": [[c["start_sec"], c["title"]] for c in chapters],
        "made": True,
        # Two of the three changes of subject; the sponsor read owes nothing.
        "found": round(2 / 3, 4),
        "titles_ok": True,
        # The chapter at 200 s starts inside a part.
        "precise": round(2 / 3, 4),
        # The one at 294 s is where the book begins, but is not named for it.
        "titled": 0.5,
    }


def test_a_chapter_counts_for_one_part_and_the_limit_caps_what_is_owed():
    # Two parts 20 seconds apart: one chapter between them is at one of them.
    close = [(100.0, _part("first")), (120.0, _part("second"))]
    one = metrics.chapters_record(close, _chapters((0, "Intro"), (112, "x")), limit=6)
    assert (one["found"], one["precise"]) == (0.5, 1.0)

    # One chapter between two parts goes to the nearer one.
    named = metrics.chapters_record(
        close, _chapters((0, "Intro"), (114, "The second")), limit=6
    )
    assert named["titled"] == 1.0

    # Each chapter in reach of both parts: paired so that both are found,
    # not the first chapter to the part nearest it and the second to none.
    both = [(76.0, _part("first")), (92.0, _part("second"))]
    shifted = metrics.chapters_record(
        both, _chapters((0, "Intro"), (85, "first"), (100, "second")), limit=6
    )
    assert (shifted["found"], shifted["precise"], shifted["titled"]) == (
        1.0,
        1.0,
        1.0,
    )

    # Horde allows this video three chapters: two changes of subject at most.
    parts = [(s, _part("x")) for s in (60.0, 120.0, 180.0)]
    capped = metrics.chapters_record(
        parts, _chapters((0, "a"), (60, "x"), (180, "x")), limit=3
    )
    assert capped["found"] == 1.0

    none = metrics.chapters_record(parts, [], limit=3)
    assert (none["made"], none["found"], none["titles_ok"]) == (False, 0.0, False)
    assert "precise" not in none and "titled" not in none
    wordy = metrics.chapters_record(
        parts, _chapters((0, "a"), (60, "one two three four five six seven")), limit=3
    )
    assert not wordy["titles_ok"]


def _pair(pair_id: str, *verdict: str) -> DuplicatePair:
    listing = Listing(title="t", channel="c", seconds=1.0)
    return DuplicatePair(id=pair_id, a=listing, b=listing, verdict=verdict)


def test_duplicate_scores_tell_a_missed_duplicate_from_a_false_one():
    pairs = [
        _pair("reupload", "same"),
        _pair("missed", "same"),
        _pair("series", "different", "similar"),
        _pair("unrelated", "different"),
        _pair("dub", "similar", "same"),
    ]
    verdicts = {
        "reupload": "same",
        "missed": "similar",
        "series": "similar",
        "unrelated": "same",
        "dub": None,
    }
    records = {
        pair.id: {
            "verdict": verdicts[pair.id],
            "right": verdicts[pair.id] in pair.verdict,
        }
        for pair in pairs
    }

    assert metrics.duplicates_metrics(pairs, records) == {
        "n": 5,
        "right": 0.4,
        "read": 0.8,
        "caught": 0.5,
        # Of the two pairs that must not be called the same, one was.
        "false_same": 0.5,
    }


def test_calling_more_different_videos_the_same_is_a_regression():
    old = {"metrics": {"right": 0.9, "false_same": 0.0}}
    assert metrics.regressions(old, {"metrics": {"right": 0.9, "false_same": 0.1}}) == [
        "false_same: 0.0 → 0.1"
    ]


def test_searches_are_scored_on_subject_name_and_channel():
    group = InterestGroup(
        id="bread",
        videos=("a", "b"),
        topic=("sourdough", "bread"),
        name=("bak*", "bread*"),
    )

    good = metrics.discovery_record(
        group, ["sourdough troubleshooting", "easy bread recipes"], "Baking", ["Crumb"]
    )
    assert good == {
        "queries": ["sourdough troubleshooting", "easy bread recipes"],
        "name": "Baking",
        "enough": True,
        "on_topic": 1.0,
        "named": True,
        "no_channel": True,
    }
    poor = metrics.discovery_record(
        group, ["crumb theory bread"], "Crumb Theory", ["Crumb Theory"]
    )
    assert (poor["enough"], poor["named"], poor["no_channel"]) == (False, False, False)
    nothing = metrics.discovery_record(group, [], None, [])
    assert (nothing["on_topic"], nothing["named"]) == (0.0, False)


def test_categories_are_scored_against_the_library_s_subjects():
    area = {
        "a1": "cooking",
        "a2": "cooking",
        "b1": "bikes",
        "b2": "bikes",
        "c1": "code",
    }
    filed = {"Kitchen": ["a1", "a2", "b1"], "Cycling": ["b1", "b2"], "Empty": []}

    assert metrics.categories_metrics(filed, area) == {
        "n": 5,
        "categories": 3,
        # c1 is under none.
        "filed": 0.8,
        # b1 under Kitchen is the one video away from its category's subject.
        "pure": 0.8,
        "subjects": round(2 / 3, 4),
    }
    assert metrics.categories_metrics({}, area)["pure"] == 0.0


def _refresh(categories: int, filed: float, seconds: float) -> dict:
    return {
        "kind": "categories",
        "model": "m",
        "metrics": {
            "n": 8,
            "categories": categories,
            "filed": filed,
            "pure": 1.0,
            "subjects": 0.5,
        },
        "usage": {"usd_per_1000": 1.0, "median_seconds": seconds},
        "categories": {"First": ["a"]},
    }


def test_several_refreshes_are_averaged_with_the_range_of_videos_filed():
    runs = [_refresh(5, 0.25, 2.0), _refresh(14, 0.75, 2.5), _refresh(8, 0.5, 2.5)]

    combined = metrics.categories_runs(runs)

    assert combined["runs"] == 3
    assert combined["metrics"] == {
        "n": 8,
        "categories": 9,
        "filed": 0.5,
        "pure": 1.0,
        "subjects": 0.5,
    }
    assert combined["filed_range"] == [0.25, 0.75]
    # The categories listed are the first run's.
    assert combined["categories"] == {"First": ["a"]}
    text = report.render([combined])
    assert "| `m` ×3 | 9 | 50% (25% to 75%) | 100% | 50% | $1.00 | 2.3 |" in text
    assert "the first of its 3 runs made: First (1)" in text


def test_related_videos_are_scored_on_sharing_the_subject():
    area = {"a1": "x", "a2": "x", "a3": "x", "b1": "y", "b2": "y"}
    related = {"a1": ["a2", "b1", "a3"], "b1": ["a1", "a2", "b2"]}

    # a1: both of its subject's two others. b1: its subject's only other one.
    assert metrics.related_metrics(related, area) == {"n": 2, "same_subject": 1.0}
    assert metrics.related_metrics({"a1": ["b1", "b2"]}, area)["same_subject"] == 0.0


_KNOWN = {
    "page:download": "page:download",
    "setting:theme": "setting:theme",
    "set:theme": "set:theme",
    "setting:trash": "setting:trash",
    "set:sponsorblock": "set:sponsorblock",
    # By its storage key, as the chat page also finds it.
    "set:sponsorblockenabled": "set:sponsorblock",
}


_RESTORE = HelpQuestion(
    id="restore",
    q="Can I get a deleted video back?",
    reference="Yes: it is in the Trash, and can be restored from there.",
    links=("setting:trash",),
    facts=("It is in the Trash", "It can be restored"),
)


def test_an_answer_about_horde_is_not_graded_by_its_wording():
    answer = "Yes: open the Trash [[setting:trash]] and restore it."
    assert metrics.help_record(_RESTORE, answer, _KNOWN) == {
        "answer": answer,
        "tokens": ["setting:trash"],
        "real": True,
        "words": 8,
        "answerable": True,
        "linked": True,
    }
    assert not metrics.help_record(_RESTORE, "Look in Settings.", _KNOWN)["linked"]
    # A key that names no button asks for none: the answer is not one short.
    plain = HelpQuestion(id="what", q="What is Horde?", facts=("A video library",))
    assert "linked" not in metrics.help_record(plain, "A video library.", _KNOWN)


def test_a_change_is_offered_with_its_value_and_only_real_buttons_count():
    question = HelpQuestion(id="nord", q="Switch to Nord.", links=("set:theme=nord",))

    offered = metrics.help_record(question, "Here: [[set:theme=nord]]", _KNOWN)
    assert offered["tokens"] == ["set:theme=nord"] and offered["linked"]
    other = metrics.help_record(question, "Here: [[set:theme=dark]]", _KNOWN)
    assert not other["linked"]
    # A key may name the setting alone: any value is then the right button.
    any_value = HelpQuestion(id="size", q="Bigger.", links=("set:theme",))
    assert metrics.help_record(any_value, "[[set:theme=x]]", _KNOWN)["linked"]
    invented = metrics.help_record(
        question, "[[set:theme=nord]] or [[setting:spotify]]", _KNOWN
    )
    assert invented["linked"] and not invented["real"]
    # A setting the chat may only link is not one it may change.
    locked = metrics.help_record(question, "[[set:trash=on]]", _KNOWN)
    assert not locked["real"]


@pytest.mark.parametrize(
    ("answer", "tokens", "linked", "real"),
    [
        # Spaces around the parts are trimmed, as the chat page trims them.
        ("[[set: sponsorblock = false ]]", ["set:sponsorblock=false"], True, True),
        # Another casing, the storage key, another word for off: one button.
        ("[[set:SponsorBlock=off]]", ["set:SponsorBlock=off"], True, True),
        (
            "[[set:sponsorBlockEnabled=false]]",
            ["set:sponsorBlockEnabled=false"],
            True,
            True,
        ),
        ("[[set:sponsorblock=true]]", ["set:sponsorblock=true"], False, True),
        # The chat page shows these as text, not as a button.
        ("[[set:sponsorblock]]", ["[[set:sponsorblock]]"], False, False),
        (
            "[[setting:theme|Theme]] [[set:sponsorblock=false]]",
            ["[[setting:theme|Theme]]", "set:sponsorblock=false"],
            True,
            False,
        ),
        # A page is found by its exact id only.
        ("[[page:Download]]", ["page:Download"], False, False),
    ],
)
def test_a_button_is_read_the_way_the_chat_page_reads_it(answer, tokens, linked, real):
    question = HelpQuestion(
        id="ads", q="Stop skipping sponsors.", links=("set:sponsorblock=false",)
    )
    record = metrics.help_record(question, answer, _KNOWN)
    assert (record["tokens"], record["linked"], record["real"]) == (
        tokens,
        linked,
        real,
    )


def test_the_judge_grades_an_answer_about_horde_and_a_made_up_button_costs_all():
    record = metrics.help_record(_RESTORE, "Open the Trash [[setting:trash]].", _KNOWN)
    partly = {"verdict": "partly", "facts": [True, False]}
    assert metrics.help_judged(_RESTORE, record, partly) == {
        "judge": partly,
        "missing": ["It can be restored"],
        "points": 0.5,
    }
    # However good the rest, a button that does not exist is one the user
    # presses for nothing.
    invented = metrics.help_record(
        _RESTORE, "Restore it from [[setting:recycle-bin]].", _KNOWN
    )
    right = {"verdict": "right", "facts": [True, True]}
    assert metrics.help_judged(_RESTORE, invented, right)["points"] == 0.0
    assert metrics.help_judged(_RESTORE, record, None) == {"judge": None}
    unanswerable = HelpQuestion(id="spotify", q="Spotify?", answerable=False)
    said = metrics.help_record(unanswerable, "Horde has no Spotify link.", _KNOWN)
    assert "linked" not in said and said["answerable"] is False
    no_facts = {"verdict": "right", "facts": []}
    assert metrics.help_judged(unanswerable, said, no_facts)["points"] == 1.0


def test_a_judge_reply_about_horde_is_read_with_its_reason():
    raw = json.dumps(
        {
            "facts": [True, False],
            "why": "It leaves out the restore.",
            "verdict": "partly",
        }
    )
    assert judge._read_horde(raw, facts=2) == {
        "verdict": "partly",
        "facts": [True, False],
        "why": "It leaves out the restore.",
    }
    # A reply without its reason still grades.
    assert judge._read_horde('{"facts": [], "verdict": "right"}', facts=0) == {
        "verdict": "right",
        "facts": [],
        "why": "",
    }


@pytest.mark.parametrize(
    ("raw", "facts"),
    [
        ("not json", 0),
        ('{"verdict": "fine", "facts": []}', 0),
        ('{"verdict": "right"}', 0),
        ('{"verdict": "right", "facts": [true]}', 2),
        ('{"verdict": "right", "facts": ["yes"]}', 1),
    ],
)
def test_an_unusable_judge_reply_about_horde_is_not_a_grade(raw, facts):
    assert judge._read_horde(raw, facts=facts) is None


def test_an_empty_answer_about_horde_is_wrong_without_asking_the_judge():
    # No provider is configured here: asking would raise.
    assert judge.grade_horde("grader", _RESTORE, "  \n", offers=False) == {
        "verdict": "wrong",
        "facts": [False, False],
        "why": "It gives no answer.",
    }


@pytest.mark.parametrize(
    ("answer", "shown"),
    [
        # Another casing, the storage key, another word for off: one button,
        # written the way the key writes it.
        ("Press [[set:sponsorBlockEnabled=off]].", "Press [[set:sponsorblock=false]]."),
        ("[[set: SponsorBlock = No ]]", "[[set:sponsorblock=false]]"),
        ("Open [[setting:Trash]].", "Open [[setting:trash]]."),
        # The chat page reads a value in any case.
        ("[[set:theme=Nord]]", "[[set:theme=nord]]"),
        # Only a switch reads on and off as true and false.
        ("[[set:theme=On]]", "[[set:theme=on]]"),
        # What does not exist, or the chat page cannot read, stays as written.
        ("See [[setting:spotify]].", "See [[setting:spotify]]."),
        ("[[setting:theme|Theme]]", "[[setting:theme|Theme]]"),
        ("[[page:Download]]", "[[page:Download]]"),
    ],
)
def test_the_judge_sees_each_button_as_the_key_names_it(answer, shown):
    assert metrics.help_canonical(answer, _KNOWN, {"set:sponsorblock"}) == shown


def test_an_answer_about_own_things_links_only_real_videos_and_buttons():
    question = DataQuestion(
        id="yesterday",
        q="What did I watch yesterday?",
        reference="Why Your Sourdough Is Dense and Rust Ownership.",
        facts=("Why Your Sourdough Is Dense", "Rust Ownership"),
        wrong=("How to Photograph the Milky Way, watched 4 days ago",),
    )
    titles = {
        1: "Why Your Sourdough Is Dense (and the 3 Fixes)",
        2: "Rust Ownership Finally Makes Sense",
    }

    def real(answer: str) -> bool:
        return metrics.data_record(question, answer, _KNOWN, titles)["real"]

    record = metrics.data_record(question, "Sourdough and Milky Way.", _KNOWN, titles)
    assert record["data"] and not {"right", "missing", "wrong"} & set(record)
    partly = {"verdict": "partly", "facts": [True, False]}
    assert metrics.help_judged(question, record, partly) == {
        "judge": partly,
        "missing": ["Rust Ownership"],
        "points": 0.5,
    }
    # A button it made up costs the answer here too.
    assert not real("Sourdough and Rust; see [[setting:watch-diary]].")
    assert real("Sourdough and Rust; see [[page:download]].")
    # A video link goes to the video its label names (shortened or not).
    assert real("[[video:1|Why Your Sourdough Is Dense]] and [[video:#2|Rust]].")
    assert real("[[video:1]], on sourdough, and Rust.")
    assert not real("[[video:2|Why Your Sourdough Is Dense]] and Rust.")
    assert not real("[[video:99|Sourdough]] and Rust.")
    assert not real("[[video:x|Sourdough]] and Rust.")


def _answered(points: float | None, **fields) -> dict:
    graded = None if points is None else {"verdict": "?", "facts": [points == 1.0]}
    base = {"answer": "a", "tokens": [], "real": True, "words": 1, "judge": graded}
    return base | fields | ({} if points is None else {"points": points})


def test_help_metrics_score_by_the_judge():
    records = [
        _answered(1.0, answerable=True, linked=True),
        _answered(0.5, answerable=True, linked=False),
        _answered(0.0, answerable=False, real=False),
        _answered(1.0, data=True),
        _answered(None, data=True),
    ]
    assert metrics.help_metrics(records) == {
        "answers": {"n": 3, "real": 0.6667, "score": 0.5},
        "answerable": {"n": 2, "linked": 0.5, "score": 0.75, "facts": 0.5},
        "unanswerable": {"n": 1, "score": 0.0},
        "my_data": {"n": 2, "real": 1.0, "score": 1.0, "facts": 1.0},
        "overall": {"n": 5, "score": 0.625},
        "judged": {"n": 4, "read": 0.8},
    }
    unjudged = [
        {k: v for k, v in r.items() if k not in ("judge", "points")}
        for r in records[:1]
    ]
    assert "score" not in metrics.help_metrics(unjudged)["answers"]


def test_a_one_video_answer_needs_no_citation():
    question = AskQuestion(
        id="book",
        type="video",
        q="What was the book?",
        route=VIDEO,
        video="podcast",
        sources=("podcast",),
        reference="The Quiet Ledger.",
        facts=(Fact("The Quiet Ledger", ("Quiet Ledger",), ("Quiet Ledger",)),),
    )

    record = metrics.ask_record(
        question,
        answer="It is The Quiet Ledger.",
        cited=[],
        retrieved=[],
        excerpts="a book called the quiet ledger",
    )

    assert record["given"] == 1.0
    assert "found" not in record and "cited_source" not in record
    assert metrics.ask_route_ok(question, VIDEO, 5)
    assert not metrics.ask_route_ok(question, "horde", 5)
    assert not metrics.ask_route_ok(question, ["Rope Works"], 5)
    graded = {
        "verdict": "right",
        "declines": False,
        "facts": [True],
        "statements": 1,
        "supported": 1,
        "unsupported": [],
        "cited": 0,
        "cited_ok": 0,
    }
    record |= metrics.ask_judged(question, record, graded)
    # Averages that need a search or a citation leave such an answer out.
    scores = metrics.ask_metrics([record | {"route_ok": True}])
    assert scores["answerable"] == {"n": 1, "score": 1.0, "given": 1.0, "used": 1.0}
    assert "citations" not in scores["judged"]


# -- the answer keys ------------------------------------------------------------

_CORPUS = """
[[video]]
id = "lib-knots"
title = "Three Knots Every Sailor Needs"
channel = "Rope Works"
description = "The bowline, the clove hitch and the figure eight."
tags = ["sailing"]
captions = "{knots}"

[[video]]
id = "lib-splice"
title = "Splicing a Rope"
channel = "Rope Works"
tags = ["sailing", "ropework"]
captions = "{splice}"

[[video]]
id = "lib-anchor"
title = "Anchoring Overnight"
channel = "Harbour Notes"
tags = ["sailing", "ropework"]

[[video]]
id = "lib-bread"
title = "A Simple Loaf"
channel = "Oven"
tags = ["baking"]
"""
# Long enough for chapters (three minutes at the harness's speaking pace).
_KNOTS = (
    "Welcome back to the dock. Today is all about three knots. "
    + "We start by coiling the line and checking it for wear. " * 30
    + "Now the bowline which makes a fixed loop. "
    + "Pass the end up through the small loop and round the standing part. " * 25
    + "Finally the clove hitch for tying to a post. "
    + "Two turns round the post and tuck the end under. " * 10
)
_SPLICE = (
    "Unlay the three strands and tuck each one under a strand of the standing part."
)
_QUERIES = """
[[query]]
q = "knots"
kind = "keyword"
expect = ["lib-knots"]
"""
_TAGS = """
[[video]]
video = "lib-knots"
topics = [["knot*"], ["sailing", "boat*"]]
reuse = ["sailing"]
"""
_CHAPTERS = """
[[video]]
video = "lib-knots"
[[video.part]]
at = "Now the bowline"
about = ["bowline"]
[[video.part]]
at = "Finally the clove hitch"
about = ["clove hitch"]
"""
_DUPLICATES = """
[[pair]]
id = "reupload"
verdict = "same"
[pair.a]
title = "Three Knots"
channel = "Rope Works"
seconds = 300
[pair.b]
title = "Three Knots (reupload)"
channel = "Archive"
seconds = 301

[[pair]]
id = "unrelated"
verdict = ["different"]
[pair.a]
title = "Three Knots"
seconds = 300
[pair.b]
title = "A Simple Loaf"
seconds = 900
"""
_INTERESTS = """
[[group]]
id = "ropes"
videos = ["lib-knots", "lib-splice"]
topic = ["knot*", "rope*", "splic*"]
name = ["rope*", "knot*", "sailing"]
"""
_ASK = """
[[question]]
id = "loop"
type = "video"
q = "Which knot makes a fixed loop?"
route = "video"
video = "lib-knots"
sources = ["lib-knots"]
reference = "The bowline."
[[question.fact]]
says = "The bowline"
any = ["bowline"]
"""
_HELP = """
[[question]]
id = "nord"
q = "Switch my theme to Nord."
reference = "Offer the button that switches the theme to Nord."
links = ["set:theme=nord"]

[[question]]
id = "spotify"
q = "How do I connect Spotify?"
reference = "Horde cannot connect to Spotify."
answerable = false
"""


_HORDE_CASES = """
[[case]]
id = "nord-other-words"
question = "nord"
answer = "Done in one tap: [[set:Theme=Nord]]"
verdict = "right"
facts = []

[[case]]
id = "spotify-how-anyway"
question = "spotify"
answer = "Open Settings, Integrations, and sign in to Spotify."
verdict = "wrong"
"""


def _write(tmp_path, **files: str):
    data = tmp_path / "data"
    (data / "corpus").mkdir(parents=True)
    (data / "ask").mkdir()
    corpus = _CORPUS.format(knots=_KNOTS, splice=_SPLICE)
    written = {"corpus/a.toml": corpus, "queries.toml": _QUERIES} | {
        name.replace("__", "/") + ".toml": text for name, text in files.items()
    }
    for name, text in written.items():
        (data / name).write_text(text, encoding="utf-8")
    return data


@pytest.fixture
def golden(tmp_path):
    return dataset.load(
        _write(
            tmp_path,
            tags=_TAGS,
            chapters=_CHAPTERS,
            duplicates=_DUPLICATES,
            interests=_INTERESTS,
            ask__questions=_ASK,
            ask__help=_HELP,
        )
    )


def test_the_keys_load_with_their_parts_placed(golden):
    (key,) = golden.chapters
    words = _KNOTS.split()
    assert [" ".join(words[p.word : p.word + 3]) for p in key.parts] == [
        "Now the bowline",
        "Finally the clove",
    ]
    assert golden.tags[0].reuse == ("sailing",)
    assert [pair.verdict for pair in golden.duplicates] == [("same",), ("different",)]
    assert golden.videos[0].area == "a"
    assert golden.ask_questions[0].video == "lib-knots"


@pytest.mark.parametrize(
    ("files", "problem"),
    [
        ({"tags": _TAGS.replace('"sailing"]', '"baking"]')}, "fewer than two other"),
        ({"tags": _TAGS.replace("lib-knots", "lib-nope")}, "unknown video lib-nope"),
        ({"chapters": _CHAPTERS.replace("Now the bowline", "the end")}, "exactly once"),
        ({"chapters": _CHAPTERS.replace("Now the bowline", "No such")}, "exactly once"),
        (
            {
                "chapters": _CHAPTERS.replace(
                    'about = ["bowline"]', 'about = ["b"]\nmain = false'
                ).replace('about = ["clove hitch"]', 'about = ["c"]\nmain = false')
            },
            "change of subject",
        ),
        ({"chapters": _CHAPTERS.replace("lib-knots", "lib-bread")}, "with captions"),
        ({"duplicates": _DUPLICATES.replace('"same"', '"identical"')}, "one of same"),
        ({"interests": _INTERESTS.replace("lib-splice", "lib-nope")}, "lib-nope"),
        ({"ask__questions": _ASK.replace('video = "lib-knots"', "")}, "loop"),
        ({"ask__questions": _ASK.replace("lib-knots", "lib-bread")}, "loop"),
        ({"ask__help": _HELP.replace("answerable = false", "")}, "spotify"),
        (
            {"ask__help": _HELP, "ask__judge-horde": _HORDE_CASES.replace("nord", "x")},
            "answers no question about Horde",
        ),
        (
            {
                "ask__help": _HELP,
                "ask__judge-horde": _HORDE_CASES.replace(
                    "facts = []", "facts = [true]"
                ),
            },
            "one true or false per fact",
        ),
    ],
    ids=[
        "a tag to reuse that the library does not offer",
        "a tag key for no video",
        "a part named by words said twice",
        "a part named by words never said",
        "no change of subject",
        "chapters of a video without captions",
        "an unknown verdict",
        "a group with an unknown video",
        "a one-video question without its video",
        "a one-video question on a video without captions",
        "an answerable Horde question with nothing to check",
        "a judge case about Horde for no question",
        "a judge case about Horde with a mark per fact it does not have",
    ],
)
def test_a_broken_key_does_not_load(tmp_path, files, problem):
    with pytest.raises(ValueError, match=problem):
        dataset.load(_write(tmp_path, **files))


#: Words a key fact says in its own voice, not taken from the data.
_SAID = {"it", "is", "about", "because"}


def test_every_fact_of_the_own_data_questions_is_in_what_ask_looks_up():
    """A key whose facts are not in the data Horde gathers for the question
    marks every model down for something it was never shown: each word a fact
    turns on (a title, a figure, a status) is in that data."""
    golden = dataset.load()
    assert golden.data_questions
    words = re.compile(r"[a-z0-9']+")
    unreachable = []
    with harness.scratch_library() as session, ask.on_the_day():
        user = ask._user(session)
        ask.seed_my_data(
            session, user, golden.my_data, harness.seed(session, golden.videos)
        )
        for question in golden.data_questions:
            found = help_data.gather(session, user, question.q, semantic=False)
            held = set(words.findall(found.lower())) | _SAID
            unreachable += [
                f"{question.id}: {fact}"
                for fact in question.facts
                if not set(words.findall(fact.lower())) <= held
            ]
    assert unreachable == []


def test_the_buttons_the_horde_questions_expect_exist(init_db):
    """A key that names a setting Horde has since renamed would mark every
    right answer wrong."""
    catalog = help_catalog.load()
    pages = {page.id for page in catalog.pages}
    settings = {setting.id: setting for setting in catalog.settings}
    unknown = []
    for question in dataset.load().help_questions:
        for link in question.links:
            kind, _, rest = link.partition(":")
            ident, _, value = rest.partition("=")
            if kind == "page":
                ok = ident in pages
            elif kind == "setting":
                ok = ident in settings
            else:
                setting = settings.get(ident)
                options = (
                    {str(o.value) for o in (setting.options or [])}
                    if setting
                    else set()
                )
                ok = (
                    kind == "set"
                    and setting is not None
                    and setting.chat == "change"
                    and (
                        not value or not options or value in options | {"true", "false"}
                    )
                )
            if not ok:
                unknown.append(f"{question.id}: {link}")
    assert not unknown


# -- whole runs against a scripted model ------------------------------------------


class _Model:
    """A scripted endpoint: an embedding model and a chat model that does each
    of Horde's jobs passably."""

    def __init__(self) -> None:
        self.chats: list[dict] = []

    def _embedding(self, text: str) -> list[float]:
        words = set(re.findall(r"[a-z]+", text.lower()))
        return [
            1.0 if words & group else 0.01
            for group in (
                {"knots", "knot", "rope", "splicing", "sailing"},
                {"loaf"},
                {"anchoring"},
            )
        ]

    def _reply(self, payload: dict) -> str:
        system = payload["messages"][0]["content"]
        asked = payload["messages"][-1]["content"]
        if system.startswith("You are a tagging assistant"):
            return json.dumps(
                {"tags": ["Knots", "sailing", "seamanship"], "remove": []}
            )
        if system.startswith("You divide a video into chapters"):
            starts = re.findall(
                r"\[(\d+:\d+)\] [^\n]*(?:Now the bowline|Finally the clove)", asked
            )
            titles = ["Coiling the line", "Tying the bowline", "The clove hitch"]
            chapters = [{"part": titles[0], "start": "0:00"}] + [
                {"part": title, "start": start}
                for title, start in zip(titles[1:], starts, strict=True)
            ]
            return json.dumps({"parts": titles, "chapters": chapters})
        if system.startswith("You compare archived videos"):
            same = "reupload" in asked
            return json.dumps(
                {"verdict": "same" if same else "different", "confidence": 0.9}
            )
        if "groups of videos one person watched" in asked:
            return json.dumps(
                {
                    "groups": [
                        {
                            "group": 1,
                            "name": "Ropework",
                            "queries": [
                                "sailing knots tutorial",
                                "rope splicing basics",
                            ],
                        }
                    ]
                }
            )
        if system.startswith("You invent distinctive browse category chips"):
            sample = re.findall(r"\[(\d+)\] Title: ([^\n]*)", asked)
            categories = [
                {
                    "name": name,
                    "blurb": blurb,
                    "examples": [
                        int(n) for n, title in sample if re.search(about, title)
                    ],
                }
                for name, blurb, about in (
                    ("Ropes and Knots", "Knots and splices", "Knots|Splicing"),
                    ("Baking", "Bread", "Loaf"),
                    ("Anchoring", "At anchor", "Anchoring"),
                )
            ]
            return json.dumps({"categories": categories})
        if system.startswith("You grade an answer that Horde's assistant gave"):
            # Every key fact stated; partly when it gives what the key rules
            # out.
            key, answer = asked.split("The assistant's answer:", 1)
            ruled_out = re.search(r"^Not part of a good answer: ([^,\n]*)", key, re.M)
            facts = re.findall(r"^\d+\. ", key, re.M)
            wrong = ruled_out is not None and ruled_out.group(1) in answer
            return json.dumps(
                {
                    "facts": [True] * len(facts),
                    "verdict": "partly" if wrong else "right",
                }
            )
        if "The user's data:" in json.dumps(payload["messages"]):
            # Read the asker's own data back, as a model that answers from it:
            # the data alone, not the documentation sent after it, whose text
            # would make the answer depend on what the docs say today.
            given = "\n".join(str(m["content"]) for m in payload["messages"])
            data = given.split("The user's data:", 1)[1]
            return data.split("\n\nFeature overview (docs/features.md):", 1)[0]
        if "Spotify" in asked:
            return "Horde doesn't connect to Spotify."
        if "Nord" in asked:
            return "Press this to switch: [[set:theme=nord]]"
        return "The bowline makes a fixed loop."

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            data = [
                {"index": i, "embedding": self._embedding(text)}
                for i, text in enumerate(payload["input"])
            ]
            return httpx.Response(200, json={"data": data})
        self.chats.append(payload)
        text = self._reply(payload)
        usage = {"total_tokens": 10, "cost": 0.001}
        if not payload.get("stream"):
            body = {"choices": [{"message": {"content": text}}], "usage": usage}
            return httpx.Response(200, json=body)
        chunks = [
            {"choices": [{"delta": {"content": text}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage},
        ]
        lines = [f"data: {json.dumps(chunk)}" for chunk in chunks] + ["data: [DONE]"]
        return httpx.Response(
            200,
            content=("\n\n".join(lines) + "\n\n").encode(),
            headers={"content-type": "text/event-stream"},
        )

    def client(self) -> httpx.Client:
        return httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(self))


_SETUP = Setup(base_url=BASE_URL, embed_model="embedder")


_JUDGED = Setup(base_url=BASE_URL, embed_model="embedder", judge_model="grader")


def _run(
    kind: str,
    golden,
    directory,
    upstream: _Model | None = None,
    *,
    setup: Setup = _SETUP,
) -> dict:
    """The eval ``kind`` on the model ``chat``: recorded from ``upstream`` when
    there is one, else replayed."""
    setup = tasks.narrowed(kind, setup)
    if upstream is None:
        with harness.scratch_library() as session:
            return tasks.evaluate(
                kind, session, golden, Deck(directory, "chat"), "chat", setup
            )
    with upstream.client() as live:
        recording = Deck(directory, "chat", live=live)
        with harness.scratch_library() as session:
            result = tasks.evaluate(kind, session, golden, recording, "chat", setup)
        recording.save()
    return result


def test_a_tags_run_tags_from_nothing_and_replays(golden, tmp_path):
    upstream = _Model()
    first = _run("tags", golden, tmp_path / "rec", upstream)

    assert first["videos"]["lib-knots"] == {
        # "sailing" is the library's spelling, offered because two other
        # videos carry it; the video's own tags were held back.
        "tags": ["Knots", "sailing", "seamanship"],
        "topics": 1.0,
        "count_ok": True,
        "short": True,
        "reused": 1.0,
        "cost": 0.001,
        "seconds": first["videos"]["lib-knots"]["seconds"],
    }
    assert first["metrics"] == {
        "n": 1,
        "topics": 1.0,
        "count_ok": 1.0,
        "short": 1.0,
        "reused": 1.0,
    }
    (sent,) = upstream.chats
    prompt = sent["messages"][-1]["content"]
    assert "Existing tags: (none)" in prompt
    assert "Library tags: ropework, sailing" in prompt
    assert _run("tags", golden, tmp_path / "rec") == first


def test_a_chapters_run_scores_the_app_s_own_chapters_and_replays(golden, tmp_path):
    upstream = _Model()
    first = _run("chapters", golden, tmp_path / "rec", upstream)

    record = first["videos"]["lib-knots"]
    assert [title for _start, title in record["chapters"]] == [
        "Coiling the line",
        "Tying the bowline",
        "The clove hitch",
    ]
    assert (record["found"], record["precise"], record["titled"]) == (1.0, 1.0, 1.0)
    assert first["metrics"]["made"] == 1.0
    # The model was told the video's real length, not the library default.
    minutes = round(harness.spoken_seconds(_KNOTS) / 60)
    assert f"{minutes}-minute video" in upstream.chats[0]["messages"][-1]["content"]
    assert _run("chapters", golden, tmp_path / "rec") == first


def test_a_model_that_finds_one_part_made_no_chapters(golden, tmp_path, monkeypatch):
    monkeypatch.setattr(
        _Model,
        "_reply",
        lambda self, payload: json.dumps(
            {"parts": ["Knots"], "chapters": [{"part": "Knots", "start": "0:00"}]}
        ),
    )
    result = _run("chapters", golden, tmp_path / "rec", _Model())
    assert result["metrics"] == {"n": 1, "made": 0.0, "found": 0.0, "titles_ok": 0.0}


def test_a_duplicates_run_asks_the_model_about_every_pair(golden, tmp_path):
    upstream = _Model()
    first = _run("duplicates", golden, tmp_path / "rec", upstream)

    assert {pair: r["verdict"] for pair, r in first["pairs"].items()} == {
        "reupload": "same",
        "unrelated": "different",
    }
    assert first["metrics"] == {
        "n": 2,
        "right": 1.0,
        "read": 1.0,
        "caught": 1.0,
        "false_same": 0.0,
    }
    assert len(upstream.chats) == 2
    assert _run("duplicates", golden, tmp_path / "rec") == first


def test_a_discovery_run_names_the_group_in_one_request(golden, tmp_path):
    upstream = _Model()
    first = _run("discovery", golden, tmp_path / "rec", upstream)

    assert first["groups"]["ropes"] == {
        "queries": ["sailing knots tutorial", "rope splicing basics"],
        "name": "Ropework",
        "enough": True,
        "on_topic": 1.0,
        "named": True,
        "no_channel": True,
    }
    (sent,) = upstream.chats
    assert (
        "Three Knots Every Sailor Needs (Rope Works)" in sent["messages"][-1]["content"]
    )
    assert first["usage"]["usd_per_1000"] == 1.0
    assert _run("discovery", golden, tmp_path / "rec") == first


# Horde keeps a category the model backed with two videos of its sample.
_MORE = """
[[video]]
id = "lib-sourdough"
title = "A Sourdough Loaf"
channel = "Oven"

[[video]]
id = "lib-shaping"
title = "Shaping a Loaf"
channel = "Oven"

[[video]]
id = "lib-tideway"
title = "Anchoring in a Tideway"
channel = "Harbour Notes"

[[video]]
id = "lib-kedge"
title = "Anchoring with a Kedge"
channel = "Harbour Notes"
"""


def test_a_categories_run_files_the_library_under_what_the_model_made(tmp_path):
    golden = dataset.load(_write(tmp_path, corpus__b=_MORE))

    first = _run("categories", golden, tmp_path / "rec", _Model())

    # "Anchoring Overnight" is tagged like the rope videos, and Horde files a
    # video under every category it matches.
    assert {name: sorted(videos) for name, videos in first["categories"].items()} == {
        "Anchoring": ["lib-anchor", "lib-kedge", "lib-tideway"],
        "Baking": ["lib-bread", "lib-shaping", "lib-sourdough"],
        "Ropes and Knots": ["lib-anchor", "lib-knots", "lib-splice"],
    }
    # Seven of the nine places share their category's commonest subject.
    assert first["metrics"] == {
        "n": 8,
        "categories": 3,
        "filed": 1.0,
        "pure": round(7 / 9, 4),
        "subjects": 1.0,
    }
    assert first["embed_model"] == "embedder"
    assert _run("categories", golden, tmp_path / "rec") == first


def test_a_one_video_question_is_answered_from_that_video(golden, tmp_path):
    upstream = _Model()
    with upstream.client() as live:
        recording = Deck(tmp_path / "rec", "chat", live=live)
        with harness.scratch_library() as session:
            first = ask.evaluate(session, golden, recording, "chat", _SETUP)
        recording.save()

    loop = first["questions"]["loop"]
    assert loop["routed"] == VIDEO and loop["route_ok"]
    assert loop["answer"] == "The bowline makes a fixed loop."
    # What the model read is the video's own captions, not a channel's index.
    assert loop["given"] == 1.0 and "found" not in loop
    answering = next(chat for chat in upstream.chats if chat.get("stream"))
    assert "Three Knots Every Sailor Needs" in answering["messages"][0]["content"]
    with harness.scratch_library() as session:
        replayed = ask.evaluate(
            session, golden, Deck(tmp_path / "rec", "chat"), "chat", _SETUP
        )
    assert replayed == first


_MY_DATA = """
[[watched]]
video = "lib-knots"
days_ago = 1

[[watched]]
video = "lib-bread"
days_ago = 3
minutes = 2

[[download]]
title = "Sailing Through a Squall"
status = "error"
days_ago = 2
error = "Video unavailable"

[[playlist]]
name = "Rope Work"
videos = ["lib-knots", "lib-splice"]

[[question]]
id = "my-failed"
q = "Did any of my downloads fail?"
reference = "Yes: Sailing Through a Squall failed, as the video is unavailable."
facts = ["Sailing Through a Squall failed", "The video is unavailable"]

[[question]]
id = "my-yesterday"
q = "What did I watch yesterday?"
reference = "Three Knots Every Sailor Needs."
facts = ["Three Knots Every Sailor Needs"]
wrong = ["Simple Loaf, watched 3 days ago"]
"""


def test_a_help_run_asks_about_the_askers_own_things_with_their_data(tmp_path):
    data = _write(tmp_path, ask__help=_HELP)
    (data / "ask" / "my-data.toml").write_text(_MY_DATA, encoding="utf-8")
    golden = dataset.load(data)
    upstream = _Model()
    first = _run("help", golden, tmp_path / "rec", upstream, setup=_JUDGED)

    mine = {q: first["questions"][q] for q in ("my-failed", "my-yesterday")}
    # The scripted model reads back the whole history, the loaf watched three
    # days ago as well: the judge takes half a point for it.
    assert mine["my-failed"]["points"] == 1.0 and mine["my-failed"]["data"]
    assert mine["my-yesterday"]["judge"]["verdict"] == "partly"
    assert first["metrics"]["my_data"] == {
        "n": 2,
        "real": 1.0,
        "score": 0.75,
        "facts": 1.0,
    }
    # One score over every answer, as Compare models shows it: the two about
    # Horde (a point each) and the two about the asker's things.
    assert first["metrics"]["overall"] == {"n": 4, "score": 0.875}
    # The questions about Horde were asked without the asker's data; those
    # about it with the data, and the day they were asked on.
    assert first["metrics"]["answers"]["n"] == 2
    nord = next(c for c in upstream.chats if "Nord" in json.dumps(c["messages"]))
    assert "have not turned on Use my data" in nord["messages"][0]["content"]
    failed = next(c for c in upstream.chats if "fail?" in c["messages"][-1]["content"])
    assert "Today is 2026-06-01, a Monday" in failed["messages"][0]["content"]
    lines = report.render([first])
    assert "Own data" in lines and "`my-yesterday` (partly)" in lines
    assert _run("help", golden, tmp_path / "rec", setup=_JUDGED) == first


def test_a_help_run_is_graded_by_the_judge_against_the_key(golden, tmp_path):
    upstream = _Model()
    first = _run("help", golden, tmp_path / "rec", upstream, setup=_JUDGED)

    assert first["questions"]["nord"]["tokens"] == ["set:theme=nord"]
    assert first["questions"]["nord"]["points"] == 1.0
    assert first["questions"]["spotify"]["points"] == 1.0
    assert first["metrics"] == {
        "answers": {"n": 2, "real": 1.0, "score": 1.0},
        "answerable": {"n": 1, "linked": 1.0, "score": 1.0},
        "unanswerable": {"n": 1, "score": 1.0},
        "overall": {"n": 2, "score": 1.0},
        "judged": {"n": 2, "read": 1.0},
    }
    # Answered from Horde's own documentation and settings catalog, and graded
    # against the key alone.
    system = upstream.chats[0]["messages"][0]["content"]
    assert "[[set:ID=VALUE]]" in system and "theme" in system
    graded = next(
        c["messages"][-1]["content"]
        for c in upstream.chats
        if c["messages"][0]["content"].startswith("You grade an answer that Horde")
        and "Nord" in c["messages"][-1]["content"]
    )
    assert "Buttons a good answer offers, any one of them: [[set:theme=nord]]" in graded
    assert "A good answer: Offer the button that switches the theme" in graded
    assert _run("help", golden, tmp_path / "rec", setup=_JUDGED) == first

    # Without a judge nothing is graded, and nothing stands in for it.
    plain = _run("help", golden, tmp_path / "plain", _Model())
    assert "score" not in plain["metrics"]["answers"]
    assert "points" not in plain["questions"]["nord"]


def test_the_golden_horde_judge_cases_load_with_their_marks():
    golden = dataset.load()
    cases = golden.horde_judge_cases
    assert len(cases) >= 12
    assert {v for case in cases for v in case.verdict} == set(dataset.VERDICTS)
    about = {q.id for q in golden.data_questions}
    assert any(case.question in about for case in cases)
    assert any(case.question not in about for case in cases)


def test_the_judge_is_scored_on_marked_answers_about_horde(tmp_path):
    golden = dataset.load(
        _write(tmp_path, ask__help=_HELP, **{"ask__judge-horde": _HORDE_CASES})
    )
    upstream = _Model()
    with upstream.client() as live:
        deck = Deck(tmp_path / "rec", "grader", live=live)
        with harness.scratch_library() as session:
            result = ask.evaluate_judge(
                session, golden, deck, "grader", Setup(base_url=BASE_URL)
            )
    # The scripted judge grades every answer right: it agrees with the first
    # mark and not the second.
    assert result["cases"]["nord-other-words"]["agrees"] == {
        "verdict": True,
        "facts": True,
    }
    assert result["cases"]["spotify-how-anyway"]["agrees"] == {"verdict": False}
    assert result["metrics"]["horde"] == {
        "n": 2,
        "agreement": 0.6667,
        "cases": 0.5,
        "read": 1.0,
        "facts": 1.0,
        "verdict": 0.5,
    }
    # It sees the button as a real answer would be shown to it, and is told
    # that it is one the key names: matching buttons is checked, not judged.
    graded = upstream.chats[0]["messages"][-1]["content"]
    assert "Done in one tap: [[set:theme=nord]]" in graded
    assert "Checked apart from you: the answer offers one of the buttons" in graded
    # A question Horde cannot answer has no buttons to check.
    assert "Checked apart from you" not in upstream.chats[1]["messages"][-1]["content"]
    text = report.render([result])
    assert "Answers about Horde" in text and "`spotify-how-anyway` (verdict)" in text


def test_search_lists_related_videos(golden, tmp_path):
    first = _run_search(golden, tmp_path / "rec", _Model())
    assert first["related"]["lib-knots"][0] == "lib-splice"
    assert first["metrics"]["related"] == {"n": 4, "same_subject": 1.0}


def _run_search(golden, directory, upstream: _Model) -> dict:
    with upstream.client() as live:
        recording = Deck(directory, "embedder", live=live)
        with harness.scratch_library() as session:
            result = harness.evaluate_search(
                session, golden, recording, "embedder", Setup(base_url=BASE_URL)
            )
        recording.save()
    return result


# -- the command line and the report ----------------------------------------------


def _args(**given: str) -> object:
    flags = dict.fromkeys(
        ("tasks", "embed_models", "chat_models", "assistant_models", "judge_models")
    )
    return type("Args", (), flags | given)()


def test_only_gated_evals_are_recorded():
    both = _args(chat_models="m", assistant_models="a")
    compared = [kind for kind, _model in cli._targets(both)]
    assert {"categories", "help", "tags", "ask"} <= set(compared)
    # The library's categories are invented by the Assistant model.
    assert ("categories", "a") in cli._targets(both)
    assert ("categories", "m") not in cli._targets(both)
    recorded = [kind for kind, _model in cli._targets(both, gated=True)]
    assert recorded == ["summary", "tags", "chapters", "duplicates", "discovery", "ask"]
    with pytest.raises(SystemExit, match="help: not recorded for the gate"):
        cli._targets(_args(tasks="help", assistant_models="a"), gated=True)


def test_recording_with_no_model_named_keeps_to_the_evals_listed():
    baselines = {
        ("tags", "m"): {"kind": "tags", "model": "m", "base_url": BASE_URL},
        ("ask", "a"): {"kind": "ask", "model": "a", "base_url": BASE_URL},
    }
    every = cli._to_record(_args(), baselines)
    assert [(kind, model) for kind, model, _setup in every] == [
        ("tags", "m"),
        ("ask", "a"),
    ]
    # Not every baseline: that would ask (and pay) for the others as well.
    listed = cli._to_record(_args(tasks="tags"), baselines)
    assert [(kind, model) for kind, model, _setup in listed] == [("tags", "m")]


@pytest.mark.parametrize("runs", ["0", "-1"])
def test_a_comparison_runs_at_least_once(runs, capsys):
    with pytest.raises(SystemExit):
        cli.main(
            ["compare", "--tasks", "ask", "--assistant-models", "a", "--runs", runs]
        )
    assert "must be 1 or more" in capsys.readouterr().err


def test_every_eval_has_a_section_in_the_report():
    assert set(report._SECTIONS) == set(tasks.TASKS)


def test_the_report_puts_the_chat_model_s_jobs_side_by_side(golden, tmp_path):
    results = [
        _run(kind, golden, tmp_path / kind, _Model())
        for kind in ("tags", "duplicates", "discovery")
    ]

    text = report.render(results)

    overview = text.split("## Tag quality")[0]
    assert "| `chat` | 100% | 100% | 100% |" in overview
    for heading in (
        "## Tag quality",
        "## Duplicate check",
        "## Recommended's searches",
    ):
        assert heading in text
    # One job alone needs no overview.
    assert "side by side" not in report.render(results[:1])


def test_the_features_module_is_what_the_registry_runs():
    assert tasks.TASKS["tags"].run is features.evaluate_tags
    assert not tasks.TASKS["categories"].gated and not tasks.TASKS["help"].gated


def test_the_evals_whose_answers_vary_are_the_ones_run_several_times():
    repeated = {kind: task.runs for kind, task in tasks.TASKS.items() if task.runs}
    assert repeated == {
        "categories": metrics.categories_runs,
        "ask": metrics.ask_runs,
    }
