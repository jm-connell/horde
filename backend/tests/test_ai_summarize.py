"""Summary extraction and empty-JSON retry (Gemini/Qwen json_object `{  }`)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.services import app_settings, library
from app.services.ai import tasks
from app.services.ai.provider import (
    assistant_message_text,
    is_empty_json_payload,
    openrouter_response_format,
)
from app.services.ai.text import SUMMARY_JSON_SCHEMA


def _captioned_video(add_video, session, tmp_dirs, **fields):
    video = add_video(**fields)
    rel = Path(video.file_path).with_suffix(".en.vtt")
    dest = tmp_dirs["downloads"] / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        "WEBVTT\n\n00:00:00.000 --> 00:00:04.000\n"
        "Riders climb a ridge at dawn and talk through gear and weather.\n",
        encoding="utf-8",
    )
    video.subtitles = library.dump_subtitles(
        [{"lang": "en", "path": rel.as_posix(), "auto": False}]
    )
    session.add(video)
    session.commit()
    session.refresh(video)
    return video


def _words(n: int = 90) -> str:
    return " ".join(["Riders climb the ridge at dawn."] * n)


def test_extract_summary_empty_json_object():
    assert tasks._extract_summary_text("{  }") == ""
    assert tasks._extract_summary_text("{}") == ""


def test_extract_summary_capitalized_key():
    assert tasks._extract_summary_text('{"Summary": "Hello there."}') == "Hello there."


def test_extract_summary_prose():
    text = "The crew rebuilds a trail bike and tests it on loose gravel."
    assert tasks._extract_summary_text(text) == text


def test_is_empty_json_payload():
    assert is_empty_json_payload("{  }")
    assert is_empty_json_payload("{}")
    assert not is_empty_json_payload('{"summary": "ok"}')
    assert not is_empty_json_payload("plain text")


def test_assistant_message_text_prefers_real_content():
    text = assistant_message_text(
        {
            "content": '{"summary": "Visible summary."}',
            "thinking": "internal draft that should be ignored",
        }
    )
    assert "Visible summary" in text
    assert "internal draft" not in text


def test_openrouter_response_format_schema():
    body = openrouter_response_format(SUMMARY_JSON_SCHEMA)
    assert body is not None
    assert body["type"] == "json_schema"
    assert body["json_schema"]["schema"]["required"] == ["summary"]
    assert openrouter_response_format("json") == {"type": "json_object"}
    assert openrouter_response_format(None) is None


OR_URL = "https://openrouter.ai/api/v1"


def _message(reply: str | dict) -> dict:
    message = reply if isinstance(reply, dict) else {"content": reply}
    finish = "length" if isinstance(reply, dict) else "stop"
    return {"choices": [{"message": message, "finish_reason": finish}]}


@pytest.fixture
def chat_model(serve_ai):
    """``chat_model(replies, url=...)``: a saved AI endpoint that answers chat
    requests with ``replies`` in turn (then ``{  }``). Returns the request bodies."""

    def start(replies: list[str | dict], *, url: str = "http://ai.test/v1"):
        bodies: list[dict] = []
        pending = list(replies)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/chat/completions"):
                bodies.append(json.loads(request.content))
                return httpx.Response(
                    200, json=_message(pending.pop(0) if pending else "{  }")
                )
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "chat-model"}]})
            return httpx.Response(404)

        serve_ai(handler)
        app_settings.save(
            {
                "ai": {
                    "enabled": True,
                    "base_url": url,
                    "api_key": "k",
                    "chat_model": "chat-model",
                }
            }
        )
        return bodies

    return start


def _summarize(client, video, *, force: bool = True):
    return client.post(
        f"/api/videos/{video.id}/ai/summarize", params={"force": str(force).lower()}
    )


def test_summarize_stores_the_summary_and_reuses_it(
    client, session, add_video, tmp_dirs, chat_model
):
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    bodies = chat_model([json.dumps({"summary": _words(15)})])

    made = _summarize(client, video, force=False)
    assert made.status_code == 200, made.text
    assert made.json()["ai_summary"] == _words(15)
    assert made.json()["ai_summary_model"] == "chat-model"
    # The model was given the video's captions and asked for JSON.
    asked = bodies[0]["messages"][-1]["content"]
    assert "Ridge ride" in asked and "talk through gear and weather" in asked
    assert bodies[0]["response_format"]["type"] == "json_schema"

    # Saved: the Watch page shows it, and asking again costs nothing.
    assert client.get(f"/api/videos/{video.id}").json()["ai_summary"] == _words(15)
    assert _summarize(client, video, force=False).json()["ai_summary"] == _words(15)
    assert len(bodies) == 1


def test_summarize_asks_again_without_json_after_an_empty_object(
    client, session, add_video, tmp_dirs, chat_model
):
    """Gemini and small local models answer ``{  }`` in JSON mode on long prompts."""
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    bodies = chat_model(["{  }", json.dumps({"summary": _words(15)})])

    res = _summarize(client, video)
    assert res.status_code == 200, res.text
    assert res.json()["ai_summary"] == _words(15)
    assert len(bodies) == 2
    assert "response_format" in bodies[0]
    assert "response_format" not in bodies[1]


def test_summarize_fails_when_both_attempts_are_empty(
    client, session, add_video, tmp_dirs, chat_model
):
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    bodies = chat_model(["{  }", "{  }"])

    res = _summarize(client, video)
    assert res.status_code == 502
    assert "empty summary" in res.json()["detail"].lower()
    assert len(bodies) == 2
    assert client.get(f"/api/videos/{video.id}").json()["ai_summary"] is None


def test_a_summary_that_is_too_short_is_continued(
    client, session, add_video, tmp_dirs, chat_model
):
    """Small models ignore the word count: they are asked to go on from their
    draft, and the two parts are stored as one summary."""
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    draft = " ".join(["Riders climb the ridge at dawn."] * 5)
    more = " ".join(["They compare tires before the long descent."] * 8)
    bodies = chat_model([json.dumps({"summary": draft}), json.dumps({"summary": more})])

    res = _summarize(client, video)
    assert res.status_code == 200, res.text
    assert res.json()["ai_summary"] == f"{draft}\n\n{more}"
    assert len(bodies) == 2  # long enough now: not asked a third time
    asked = bodies[1]["messages"][-1]["content"]
    assert "Write ONLY the continuation" in asked and draft in asked


def test_summaries_ask_for_no_thinking(
    client, session, add_video, tmp_dirs, chat_model
):
    """Thinking counts against the summary's token limit: left on, a thinking
    model's summary came back cut short, or not at all."""
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    draft = " ".join(["Riders climb the ridge at dawn."] * 5)
    bodies = chat_model([json.dumps({"summary": draft})], url=OR_URL)

    assert _summarize(client, video).status_code == 200
    # The first request and the continuation that follows a short draft.
    assert len(bodies) == 2
    assert [body["reasoning"] for body in bodies] == [{"enabled": False}] * 2


def test_a_models_thinking_is_never_stored_as_the_summary(
    client, session, add_video, tmp_dirs, chat_model
):
    """What a DeepSeek summary looked like when its thinking used the whole
    token limit: "We need answer JSON only. Need summary 75-120 words. ..."."""
    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    thinking = "We need answer JSON only. Need summary 75-120 words. " * 20
    cut_off = {"content": "", "reasoning": thinking}
    chat_model([cut_off, cut_off], url=OR_URL)

    res = _summarize(client, video)
    assert res.status_code == 502
    assert "We need answer" not in res.text
    assert client.get(f"/api/videos/{video.id}").json()["ai_summary"] is None


def test_summarize_refuses_without_captions_a_video_or_the_permission(
    client, member_client, member_user, session, add_video, tmp_dirs, chat_model
):
    from app.services.auth import accounts

    bodies = chat_model([])
    silent = add_video(title="No captions")
    res = _summarize(client, silent)
    assert res.status_code == 400 and "subtitles" in res.json()["detail"]
    assert client.post("/api/videos/999999/ai/summarize").status_code == 404

    video = _captioned_video(add_video, session, tmp_dirs, title="Ridge ride")
    accounts.update_user(session, member_user.id, granted=[])
    assert _summarize(member_client, video).status_code == 403
    assert bodies == []
