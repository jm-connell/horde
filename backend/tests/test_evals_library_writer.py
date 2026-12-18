"""Writing a test set from a sample of the user's library: the checks that keep
only keys the captions bear out, the tables in the golden set's format, and
the ``python -m evals library write`` entry point."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from evals import __main__ as cli
from evals import dataset, tomlw
from evals.library import spec as spec_mod
from evals.library import writer
from evals.library.spec import SampleVideo, WriteSpec, read_spec

CAPTIONS = (
    "So you cut into the loaf and it's gummy. Nine times out of ten that's an "
    "underproofed dough. Do the poke test: flour a finger and press in about a "
    "centimetre. Second cause is a weak starter that is not doubling within six "
    "hours. Third is hydration, going from sixty five to seventy five percent. "
    "Okay now let's talk about shaping the loaf with a bench scraper and tension. "
    "Finally the bake itself in a dutch oven at two hundred and fifty degrees. "
    # Enough words that the scratch library times the video past the app's
    # three-minute minimum for chapters.
    + " ".join(f"Rest {n} keeps the dough covered on the counter." for n in range(60))
)


def _video(**changes: Any) -> SampleVideo:
    base: dict[str, Any] = {
        "id": "v1",
        "title": "Why Your Sourdough Is Dense",
        "channel": "Crumb Theory",
        "description": "Three fixes for a tight crumb.",
        "tags": ("baking", "bread"),
        "captions": CAPTIONS,
        "duration_sec": 900.0,
        "published": "2025-03-01",
    }
    return SampleVideo(**(base | changes))


def _reply(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "facts": [["poke test"], ["weak starter", "starter"], ["seventy five percent"]],
        "subjects": [["sourdough", "loaf"], ["hydration"]],
        "parts": [
            {"at": "Okay now let's talk about shaping", "about": ["shaping"]},
            {"at": "Finally the bake itself", "about": ["bake", "dutch oven"]},
        ],
        "searches": {
            "describes": "gummy bread crumb problems",
            "captions_only": "poke test with a floured finger",
        },
        "questions": [
            {
                "q": "How do you tell if the dough is proofed?",
                "reference": "Do the poke test: press a floured finger in about a centimetre.",
                "facts": [{"says": "The poke test", "any": ["poke test"]}],
            }
        ],
    }
    return base | changes


# -- the checks ----------------------------------------------------------------


def test_check_keeps_only_wordings_in_the_captions() -> None:
    raw = _reply(
        facts=[["poke test"], ["purple dragon"], ["starter"], ["hydration", "unicorn"]]
    )
    keys, reasons = writer.check_keys(_video(), raw)
    assert keys is not None
    assert keys.facts == [["poke test"], ["starter"], ["hydration"]]
    assert any("purple dragon" in r for r in reasons)
    assert any("unicorn" in r for r in reasons)


def test_too_few_facts_drop_the_summary_key() -> None:
    keys, reasons = writer.check_keys(
        _video(), _reply(facts=[["poke test"], ["starter"]])
    )
    assert keys is not None
    assert keys.facts == []
    assert any("summary" in r for r in reasons)


def test_a_wording_of_small_words_only_is_not_kept() -> None:
    raw = _reply(facts=[["the"], ["poke test"], ["starter"], ["hydration"]])
    keys, _ = writer.check_keys(_video(), raw)
    assert keys is not None
    assert ["the"] not in keys.facts
    assert len(keys.facts) == 3


def test_summary_facts_come_from_the_captions_a_summary_reads() -> None:
    # A summary reads only the opening of long captions (the least at the
    # shortest length): a fact first said past it would mark every model
    # as missing it.
    from app.services.ai.text import summary_caption_chars

    pad = " ".join("Rest keeps the dough covered." for _ in range(400))
    captions = CAPTIONS + " " + pad
    assert len(captions) > summary_caption_chars("short")
    late = captions + " The zebra pancake trick comes last."
    raw = _reply(facts=[["poke test"], ["starter"], ["hydration"], ["zebra pancake"]])
    keys, reasons = writer.check_keys(_video(captions=late), raw)
    assert keys is not None
    assert keys.facts == [["poke test"], ["starter"], ["hydration"]]
    assert any("zebra pancake" in r and "summary" in r for r in reasons)


def test_tag_subjects_come_from_what_tagging_reads() -> None:
    # Tagging reads the title, the description and the opening captions.
    late = CAPTIONS + " The zebra pancake trick comes last."
    raw = _reply(subjects=[["sourdough"], ["zebra pancake"], ["hydration"]])
    keys, reasons = writer.check_keys(_video(captions=late), raw)
    assert keys is not None
    assert keys.subjects == [["sourdough"], ["hydration"]]
    assert any("zebra pancake" in r and "tags" in r for r in reasons)


def test_the_writer_is_shown_what_tagging_and_summaries_read() -> None:
    # Told nothing, the writer took tag subjects from anywhere in the captions
    # and most were dropped (24 of 29 in a live run).
    pad = " ".join(f"Rest {n} keeps the dough covered." for n in range(400))
    captions = CAPTIONS + " " + pad
    assert len(captions) > writer.SUMMARY_READS
    prompt = writer.writer_prompt(_video(captions=captions))
    opening = prompt.split(writer.TAGS_HEADING + "\n", 1)[1].split("\n\n", 1)[0]
    assert len(opening) <= writer.TAGS_READ
    assert captions.startswith(opening) and len(opening) > writer.TAGS_READ - 40
    body = prompt.split("Captions:\n", 1)[1]
    before, after = body.split("\n" + writer.SUMMARY_STOP + "\n")
    assert captions.startswith(before)
    assert len(before) <= writer.SUMMARY_READS
    assert (before + " " + after).strip() == writer.capped(captions)
    assert "tagging" in writer.WRITER_SYSTEM and writer.SUMMARY_STOP in (
        writer.WRITER_SYSTEM
    )


def test_short_captions_carry_no_summary_mark() -> None:
    prompt = writer.writer_prompt(_video())
    assert writer.SUMMARY_STOP not in prompt.split("Captions:\n", 1)[1]


def test_describing_search_sharing_a_title_word_is_dropped() -> None:
    raw = _reply(searches={"describes": "dense bread fixes", "captions_only": ""})
    keys, reasons = writer.check_keys(_video(), raw)
    assert keys is not None
    assert keys.searches == []
    assert any("dense" in r for r in reasons)


def test_captions_only_search_keeps_off_the_title_description_and_tags() -> None:
    from_tags = _reply(searches={"describes": "", "captions_only": "baking the loaf"})
    keys, _ = writer.check_keys(_video(), from_tags)
    assert keys is not None and keys.searches == []
    unsaid = _reply(searches={"describes": "", "captions_only": "rye spelt ratios"})
    keys, reasons = writer.check_keys(_video(), unsaid)
    assert keys is not None and keys.searches == []
    assert any("captions" in r for r in reasons)
    kept = _reply(
        searches={"describes": "", "captions_only": "poke test floured finger"}
    )
    keys, _ = writer.check_keys(_video(), kept)
    assert keys is not None
    assert keys.searches == [("poke test floured finger", "caption")]


def test_chapter_part_must_open_exactly_once() -> None:
    parts = [
        {"at": "the loaf", "about": ["loaf"]},
        {"at": "Okay now let's talk about shaping", "about": ["shaping"]},
        {"at": "Finally the bake itself", "about": ["bake"]},
    ]
    keys, reasons = writer.check_keys(_video(), _reply(parts=parts))
    assert keys is not None
    assert [at for at, _ in keys.parts] == [
        "Okay now let's talk about shaping",
        "Finally the bake itself",
    ]
    assert any("the loaf" in r for r in reasons)


def test_one_part_left_drops_the_chapter_key() -> None:
    parts = [{"at": "Finally the bake itself", "about": ["bake"]}]
    keys, reasons = writer.check_keys(_video(), _reply(parts=parts))
    assert keys is not None and keys.parts == []
    assert any("chapters" in r for r in reasons)


def test_captions_too_short_to_time_get_no_chapter_key() -> None:
    # Fifteen minutes long, but the eval times a video by its captions, and
    # these are about a minute of speech: the app would refuse to chapter it.
    sparse = CAPTIONS.split("Rest 0")[0].strip()
    video = _video(captions=sparse)
    keys, reasons = writer.check_keys(video, _reply())
    assert keys is not None
    assert keys.parts == []
    assert any("too few captions" in r for r in reasons)
    assert "Write parts: no" in writer.writer_prompt(video)


def test_captions_like_song_lyrics_get_no_chapter_key() -> None:
    chorus = " ".join(["Oh the dough is rising and the oven's hot tonight."] * 60)
    video = _video(captions=CAPTIONS.split("Rest 0")[0] + " " + chorus)
    keys, reasons = writer.check_keys(video, _reply())
    assert keys is not None
    assert keys.parts == []
    assert any("song lyrics" in r for r in reasons)


def test_short_video_gets_no_chapter_key() -> None:
    keys, _ = writer.check_keys(_video(duration_sec=300.0), _reply())
    assert keys is not None
    assert keys.parts == []


def test_a_description_that_lists_chapters_gets_no_chapter_key() -> None:
    video = _video(description="00:00 Intro\n04:30 Shaping")
    keys, reasons = writer.check_keys(video, _reply())
    assert keys is not None and keys.parts == []
    assert any("lists chapters" in r for r in reasons)


def test_a_question_needs_a_reference_and_a_fact() -> None:
    questions = [
        {
            "q": "What is the poke test?",
            "reference": "",
            "facts": [{"says": "a test", "any": ["poke test"]}],
        },
        {
            "q": "What colour is the dragon?",
            "reference": "Purple.",
            "facts": [{"says": "purple", "any": ["purple"]}],
        },
        {
            "q": "Which pot?",
            "reference": "A dutch oven.",
            "facts": [{"says": "dutch oven", "any": ["dutch oven"]}],
        },
    ]
    keys, reasons = writer.check_keys(_video(), _reply(questions=questions))
    assert keys is not None
    assert [q.q for q in keys.questions] == ["Which pot?"]
    assert any("no reference answer" in r for r in reasons)
    assert any("purple" in r for r in reasons)


@pytest.mark.parametrize("raw", ["nonsense", None, [], {"facts": "x", "subjects": 3}])
def test_a_malformed_reply_keeps_nothing(raw: Any) -> None:
    keys, reasons = writer.check_keys(_video(), raw)
    assert keys is None
    assert reasons


# -- the tables ----------------------------------------------------------------


def _kept() -> list[tuple[SampleVideo, writer.VideoKeys]]:
    first = _video()
    second = _video(
        id="v2",
        title="Starter From Scratch",
        channel="Other Channel",
        duration_sec=200.0,
    )
    kept = []
    for video in (first, second):
        keys, _ = writer.check_keys(video, _reply())
        assert keys is not None
        kept.append((video, keys))
    return kept


def _write_tables(folder: Path, tables: dict[str, dict[str, Any]]) -> None:
    for relative, doc in tables.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomlw.dumps(doc), encoding="utf-8")


def test_tables_load_as_a_dataset(tmp_path: Path) -> None:
    _write_tables(tmp_path, writer.tables_for(_kept()))
    golden = dataset.load(tmp_path)
    assert [v.id for v in golden.videos] == ["v1", "v2"]
    assert golden.videos[0].summary is not None
    assert [c.id for c in golden.chapters] == ["v1"]
    asked = {q.id: q for q in golden.ask_questions}
    page = asked["v1-q1-page"]
    channel = asked["v1-q1-channel"]
    assert page.route == "video" and page.video == "v1"
    assert channel.route == ("Crumb Theory",)
    assert "Crumb Theory" in channel.q
    assert channel.sources == ("v1",)


def test_a_video_without_a_channel_gets_no_channel_question() -> None:
    # A local file has no channel: "..., according to ?" routed to a channel
    # named "" would mark every model wrong.
    video = _video(channel="")
    keys, _ = writer.check_keys(video, _reply())
    assert keys is not None
    tables = writer.tables_for([(video, keys)])
    questions = tables["ask/questions.toml"]["question"]
    assert [q["id"] for q in questions] == ["v1-q1-page"]


def test_a_search_two_videos_share_is_kept_once(tmp_path: Path) -> None:
    tables = writer.tables_for(_kept())
    texts = [q["q"] for q in tables["queries.toml"]["query"]]
    assert len(texts) == len(set(texts))


# -- writing ---------------------------------------------------------------------


def _provider(replies: list[Any], calls: list[dict[str, Any]]) -> httpx.Client:
    """A chat endpoint answering each request with the next reply."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        calls.append(json.loads(request.content))
        reply = replies[min(len(calls), len(replies)) - 1]
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"cost": 0.002, "total_tokens": 100},
            },
        )

    return httpx.Client(
        base_url="https://chat.test/v1", transport=httpx.MockTransport(handle)
    )


def _spec(tmp_path: Path, videos: list[SampleVideo]) -> WriteSpec:
    sample = tmp_path / "sample.json"
    sample.write_text(
        json.dumps([v.__dict__ | {"tags": list(v.tags)} for v in videos]),
        encoding="utf-8",
    )
    return WriteSpec(
        chat_base_url="https://chat.test/v1",
        writer_model="writer/model",
        sample=sample,
        out_dir=tmp_path / "test-set",
    )


def test_write_builds_a_test_set_and_says_what_it_did(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    videos = [_video(), _video(id="v2", title="Starter Day One", duration_sec=200.0)]
    about = writer.write_test_set(
        _spec(tmp_path, videos), events.append, live=_provider([_reply()], calls)
    )
    assert len(calls) == 2
    assert calls[0]["model"] == "writer/model"
    golden = dataset.load(tmp_path / "test-set")
    assert len(golden.videos) == 2
    assert about["writer_model"] == "writer/model"
    assert about["counts"]["summary"] == 2
    assert about["counts"]["chapters"] == 1
    assert about["counts"]["ask"] == 4
    assert about["cost_usd"] == pytest.approx(0.004)
    assert json.loads((tmp_path / "test-set" / "about.json").read_text()) == about
    assert [e["done"] for e in events if e["event"] == "progress"][-1] == 2
    costs = [e for e in events if e["event"] == "cost"]
    assert {e["model"] for e in costs} == {"writer/model"}
    assert sum(e["cost_usd"] for e in costs) == pytest.approx(0.004)


def test_cost_is_reported_as_each_reply_arrives(tmp_path: Path) -> None:
    # A cancel kills the writer at once: what it spent by then must already
    # be reported, not added up at the end.
    events: list[dict[str, Any]] = []
    reported: list[float] = []
    inner = _provider([_reply()], [])

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            reported.append(sum(e["cost_usd"] for e in events if e["event"] == "cost"))
        return inner._transport.handle_request(request)

    live = httpx.Client(
        base_url="https://chat.test/v1", transport=httpx.MockTransport(handle)
    )
    videos = [_video(id=f"v{n}", title=f"Loaf number {n}") for n in range(3)]
    writer.write_test_set(_spec(tmp_path, videos), events.append, live=live)
    assert reported == pytest.approx([0.0, 0.002, 0.004])


def test_a_reply_that_is_not_json_is_asked_again(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    writer.write_test_set(
        _spec(tmp_path, [_video()]),
        lambda e: None,
        live=_provider(["Sure! Here is", _reply()], calls),
    )
    assert len(calls) == 2
    assert len(dataset.load(tmp_path / "test-set").videos) == 1


def test_write_fails_when_no_video_survives(tmp_path: Path) -> None:
    out = tmp_path / "test-set"
    out.mkdir()
    (out / "about.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="no video kept a checked key"):
        writer.write_test_set(
            _spec(tmp_path, [_video()]),
            lambda e: None,
            live=_provider([{"facts": []}], []),
        )
    assert (out / "about.json").read_text() == "{}"


def test_long_captions_are_cut_to_what_the_writer_read(tmp_path: Path) -> None:
    long = CAPTIONS + " filler words here." * 3000
    calls: list[dict[str, Any]] = []
    writer.write_test_set(
        _spec(tmp_path, [_video(captions=long)]),
        lambda e: None,
        live=_provider([_reply()], calls),
    )
    stored = dataset.load(tmp_path / "test-set").videos[0].captions
    assert len(stored) <= writer.CAPTION_CAP_CHARS
    shown = calls[0]["messages"][-1]["content"].split("Captions:\n", 1)[1]
    assert shown.replace(f"\n{writer.SUMMARY_STOP}\n", " ") == stored


# -- the spec and the command ----------------------------------------------------


def test_a_spec_with_a_relative_path_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "spec.json"
    path.write_text(
        json.dumps(
            {
                "kind": "write",
                "chat_base_url": "https://chat.test/v1",
                "writer_model": "w",
                "sample": "sample.json",
                "out_dir": str(tmp_path / "out"),
            }
        )
    )
    with pytest.raises(ValueError, match="absolute"):
        read_spec(path)


def test_the_command_prints_progress_and_done(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec(tmp_path, [_video()])
    path = tmp_path / "spec.json"
    path.write_text(
        json.dumps(
            {
                "kind": "write",
                "chat_base_url": spec.chat_base_url,
                "writer_model": spec.writer_model,
                "sample": str(spec.sample),
                "out_dir": str(spec.out_dir),
            }
        )
    )
    client = _provider([_reply()], [])
    monkeypatch.setattr(spec_mod, "chat_client", lambda base_url: client)
    assert cli.main(["library", "write", "--spec", str(path)]) == 0
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    # The reply's cost is printed as it arrives, before the video's progress.
    assert [e["event"] for e in events] == ["cost", "progress", "done"]
    assert events[-1] == {"event": "done", "cost_usd": pytest.approx(0.002)}


def test_the_command_reports_a_failure_as_an_error_event(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "spec.json"
    path.write_text("{}")
    assert cli.main(["library", "write", "--spec", str(path)]) == 1
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert events == [{"event": "error", "detail": "spec: unknown kind None"}]
