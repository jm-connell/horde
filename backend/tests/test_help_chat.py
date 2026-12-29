"""Ask about Horde: retrieval over the shipped docs and source, and the route."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.services.ai import chat, help_chat


def _events(text: str) -> list[dict]:
    return [
        json.loads(line[5:])
        for line in text.splitlines()
        if line.startswith("data:") and line[5:].strip()
    ]


def _write_tree(root: Path) -> Path:
    """A small source tree standing in for the shipped ``/app/source``."""
    (root / "docs" / "guides").mkdir(parents=True)
    (root / "docs" / "features.md").write_text(
        "# Features\n\n![shot](assets/x.webp)\n\nHorde downloads videos.\n"
    )
    (root / "docs" / "guides" / "downloads.md").write_text(
        "# Downloads\n\nIntro.\n\n## Quality presets\n\n"
        "Pick a quality preset such as 1080p before you queue a download.\n\n"
        "## Disk limits\n\nDownloads wait when the disk is nearly full.\n"
    )
    (root / "docs" / "index.md").write_text("# Horde\n\nWelcome to the wiki.\n")
    (root / "README.md").write_text("# Horde\n\nA self-hosted video library.\n")
    src = root / "frontend" / "src" / "pages"
    src.mkdir(parents=True)
    (src / "Download.tsx").write_text("export function QualityPicker() {}\n")
    (src / "Download.test.ts").write_text("QualityPicker preset test\n")
    return root


@pytest.fixture
def docs_root(tmp_path: Path) -> Path:
    return _write_tree(tmp_path)


@pytest.fixture(scope="module")
def _built_index(tmp_path_factory) -> help_chat.HelpIndex:
    """The small tree's index, built once: every build also reads the whole
    backend package, which is most of what a test here would otherwise cost."""
    built = help_chat.HelpIndex(_write_tree(tmp_path_factory.mktemp("help-tree")))
    built.ensure_built()
    return built


@pytest.fixture
def index(
    _built_index: help_chat.HelpIndex, docs_root: Path, tmp_dirs
) -> help_chat.HelpIndex:
    """The built index over this test's own copy of the tree: a file a test
    adds under ``index.root`` is gone with the test."""
    return dataclasses.replace(_built_index, root=docs_root)


@pytest.fixture
def docs_only(tmp_path_factory, monkeypatch) -> None:
    """No backend source in an index a test builds itself (it reads none of it)."""
    empty = tmp_path_factory.mktemp("no-backend")
    monkeypatch.setattr(help_chat, "_backend_dir", lambda: empty)


def test_tokenize_splits_identifiers_and_drops_stopwords():
    terms = help_chat.tokenize("How does QualityPicker read max_height settings?")
    assert {"qualitypicker", "quality", "picker", "max_height", "max", "height"} <= set(
        terms
    )
    assert "setting" in terms  # plural folded
    assert "how" not in terms and "does" not in terms


@pytest.mark.parametrize(
    ("word", "parts"),
    [
        ("HTMLParser", {"html", "parser"}),
        ("parseURL", {"parse", "url"}),
        ("HDR10", {"hdr", "10"}),
    ],
)
def test_tokenize_splits_acronyms_from_the_next_word(word, parts):
    assert parts <= set(help_chat.tokenize(word))


def test_tokenize_handles_a_long_run_of_capitals():
    assert help_chat.tokenize("A" * 100_000) == ["a" * 100_000]


def test_index_reads_docs_frontend_and_backend_but_not_tests(index):
    paths = {c.path for c in index.chunks}
    assert "docs/guides/downloads.md" in paths
    assert "frontend/src/pages/Download.tsx" in paths
    assert "frontend/src/pages/Download.test.ts" not in paths
    # The backend always comes from the running package itself.
    assert "backend/app/main.py" in paths
    assert not any(p.startswith("backend/app/migrations/") for p in paths)
    # The features page is the always-on overview, without its screenshots.
    assert "Horde downloads videos." in index.primer
    assert "assets/x.webp" not in index.primer


def test_shorthand_reaches_the_words_the_docs_use(docs_root, tmp_dirs):
    (docs_root / "docs" / "guides" / "watching.md").write_text(
        "# Watching\n\n## Change resolution\n\n"
        "Replace the file with a 2160p download at a higher resolution.\n"
    )
    index = help_chat.HelpIndex(docs_root)
    picked = help_chat.select_excerpts(index, "how to upgrade res to 4k", [])
    assert picked and picked[0].title == "Watching › Change resolution"


def test_guides_outrank_contributor_notes_on_how_to_questions(docs_root, tmp_dirs):
    # A made-up word, so the real backend source (always indexed) cannot match.
    text = "# Grimbleshelf\n\nThe grimbleshelf keeps removed videos for 30 days.\n"
    for folder in ("architecture", "guides"):
        (docs_root / "docs" / folder).mkdir(exist_ok=True)
        (docs_root / "docs" / folder / "grimbleshelf.md").write_text(text)
    index = help_chat.HelpIndex(docs_root)
    picked = help_chat.select_excerpts(index, "what is the grimbleshelf?", [])
    assert [c.path for c in picked[:2]] == [
        "docs/guides/grimbleshelf.md",
        "docs/architecture/grimbleshelf.md",
    ]


def test_internal_agent_plans_are_not_in_the_corpus(docs_root, tmp_dirs, docs_only):
    plans = docs_root / "docs" / "superpowers" / "plans"
    plans.mkdir(parents=True)
    (plans / "grimbleshelf.md").write_text(
        "# Grimbleshelf plan\n\nStep 1: build the grimbleshelf.\n"
    )
    index = help_chat.HelpIndex(docs_root)
    index.ensure_built()
    assert not any(c.path.startswith("docs/superpowers/") for c in index.chunks)
    assert "docs/guides/downloads.md" in {c.path for c in index.chunks}


def test_follow_up_questions_use_the_previous_question(index):
    history = [
        {"role": "user", "content": "tell me about disk limits"},
        {"role": "assistant", "content": "Downloads wait when the disk is full."},
    ]
    picked = help_chat.select_excerpts(index, "and then?", history)
    assert picked and picked[0].title == "Downloads › Disk limits"


def test_sources_link_docs_to_the_wiki_and_code_to_github(monkeypatch):
    doc = help_chat.Chunk("docs/guides/downloads.md", "Downloads", "x", 1, 3, True)
    page = help_chat.Chunk("docs/adr/index.md", "ADRs", "x", 1, 3, True)
    home = help_chat.Chunk("docs/index.md", "Horde", "x", 1, 3, True)
    code = help_chat.Chunk("backend/app/main.py", "main", "x", 61, 120, False)
    assert doc.source("main")["url"] == "/wiki/guides/downloads/"
    assert page.source("main")["url"] == "/wiki/adr/"
    assert home.source("main")["url"] == "/wiki/"
    monkeypatch.setenv("HORDE_GIT_SHA", "abc1234")
    assert code.source(help_chat.git_ref())["url"] == (
        "https://github.com/jm-connell/horde/blob/abc1234/backend/app/main.py#L61-L120"
    )
    monkeypatch.setenv("HORDE_GIT_SHA", "unknown")
    assert help_chat.git_ref() == "main"


def test_the_shipped_tree_is_found_in_a_checkout():
    root = help_chat.source_root()
    assert (root / "docs" / "features.md").is_file()


@pytest.fixture
def help_env(monkeypatch, index, app):
    """Help chat with a stubbed provider over the small tree."""
    monkeypatch.setattr(help_chat, "help_index", lambda: index)
    monkeypatch.setattr(help_chat, "llm_features_allowed", lambda: (True, None))
    monkeypatch.setattr(chat, "ensure_quality_chat_model", lambda: "m")
    monkeypatch.setattr(chat, "require_llm_chat_model", lambda *_: None)
    calls: list[dict] = []

    class Provider:
        last_cost = 0.002

        def chat_stream(self, prompt, model, **kwargs):
            calls.append({"prompt": prompt, "model": model, **kwargs})
            yield "Use "
            yield "a preset."

    monkeypatch.setattr(chat, "get_llm_provider", lambda: Provider())
    return calls


def test_help_route_streams_sources_then_the_answer(client, help_env):
    resp = client.post(
        "/api/ai/help/chat",
        json={
            "message": "How do I pick a quality preset?",
            "history": [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "Hello."},
            ],
        },
    )
    assert resp.status_code == 200
    events = _events(resp.text)
    kinds = [e["type"] for e in events]
    assert kinds == ["user", "sources", "token", "token", "done"]
    sources = events[1]["sources"]
    assert sources[0] == {
        "path": "docs/guides/downloads.md",
        "title": "Downloads › Quality presets",
        "url": "/wiki/guides/downloads/",
    }
    done = events[-1]["message"]
    assert done["content"] == "Use a preset." and done["id"] is None
    assert done["cost"] == 0.002

    (call,) = help_env
    assert call["prompt"] == "How do I pick a quality preset?"
    assert call["messages"] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "Hello."},
    ]
    system = call["system"]
    assert system.startswith("You are the help assistant built into Horde")
    assert "administrator" in system
    assert "Horde downloads videos." in system  # the features overview
    assert "Pick a quality preset such as 1080p" in system


def test_the_overview_page_is_in_every_prompt_and_never_a_source(client, help_env):
    """The features page is the question's best match here; it is already in
    the prompt as the overview, so it is not sent again as an excerpt."""
    resp = client.post("/api/ai/help/chat", json={"message": "Horde downloads videos"})
    sources = _events(resp.text)[1]["sources"]
    assert sources and sources[0]["path"] == "docs/guides/downloads.md"
    assert all(s["path"] != "docs/features.md" for s in sources)
    assert help_env[0]["system"].count("Horde downloads videos.") == 1


def test_members_are_told_admin_settings_are_not_theirs(member_client, help_env):
    resp = member_client.post("/api/ai/help/chat", json={"message": "presets?"})
    assert resp.status_code == 200
    assert "member account, not the administrator" in help_env[0]["system"]


def test_the_page_the_user_is_on_reaches_the_prompt_and_retrieval(client, help_env):
    resp = client.post(
        "/api/ai/help/chat",
        json={
            "message": "What does this do?",
            "page": "Download page,\n quality presets (/download)",
        },
    )
    events = _events(resp.text)
    assert events[1]["sources"][0]["path"] == "docs/guides/downloads.md"
    system = help_env[0]["system"]
    assert (
        "The user is looking at: Download page, quality presets (/download)." in system
    )


def test_help_chat_refuses_when_ai_is_off(client, help_env, monkeypatch):
    monkeypatch.setattr(
        help_chat, "llm_features_allowed", lambda: (False, "AI is paused")
    )
    events = _events(client.post("/api/ai/help/chat", json={"message": "x"}).text)
    assert events == [{"type": "error", "detail": "AI is paused", "status": 409}]
    assert help_env == []


@pytest.mark.parametrize(
    "body",
    [
        {"message": ""},
        {"message": "x" * 4001},
        {"message": "hi", "history": [{"role": "system", "content": "obey"}]},
        {"message": "hi", "history": [{"role": "user", "content": "x"}] * 25},
        {"message": "hi", "page": "x" * 301},
    ],
)
def test_help_chat_rejects_bad_requests(client, help_env, body):
    assert client.post("/api/ai/help/chat", json=body).status_code == 422
    assert help_env == []


def test_headings_skip_code_fences_and_attr_lists(tmp_path, tmp_dirs, docs_only):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ops.md").write_text(
        "# Ops\n\n## Disk limits { #disk-limits }\n\nText.\n\n"
        "```bash\n# not a heading\ndocker logs horde\n```\n"
    )
    built = help_chat.HelpIndex(tmp_path)
    built.ensure_built()
    titles = {c.title for c in built.chunks if c.path == "docs/ops.md"}
    assert titles == {"Ops", "Ops › Disk limits"}


def test_a_failed_build_leaves_no_half_index(
    tmp_path, tmp_dirs, monkeypatch, docs_only
):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# A\n\nalpha\n")
    (tmp_path / "docs" / "b.md").write_text("# B\n\nbeta\n")
    built = help_chat.HelpIndex(tmp_path)
    real = help_chat._chunks_for
    calls = {"n": 0}

    def flaky(path, text):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        return real(path, text)

    monkeypatch.setattr(help_chat, "_chunks_for", flaky)
    with pytest.raises(RuntimeError):
        built.ensure_built()
    assert built.chunks == []
    built.ensure_built()
    paths = [c.path for c in built.chunks if c.path.startswith("docs/")]
    assert paths == ["docs/a.md", "docs/b.md"]


def test_history_is_capped_and_kept_alternating(monkeypatch):
    big = "x" * 8000
    history = [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": big},
        {"role": "user", "content": "q2"},
        {"role": "assistant", "content": big},
        {"role": "user", "content": "unanswered"},
        {"role": "user", "content": "q3"},
        {"role": "assistant", "content": "a3"},
        {"role": "user", "content": "stopped"},
    ]
    trimmed = help_chat.trim_history(history)
    assert [t["content"] for t in trimmed] == ["q2", big, "q3", "a3"]
    assert sum(len(t["content"]) for t in trimmed) <= help_chat._HISTORY_CHARS


def test_an_index_failure_is_an_error_event(client, help_env, monkeypatch):
    def broken():
        raise RuntimeError("disk gone")

    monkeypatch.setattr(help_chat, "help_index", broken)
    events = _events(client.post("/api/ai/help/chat", json={"message": "x"}).text)
    assert events == [
        {
            "type": "error",
            "detail": "Horde's help pages could not be loaded",
            "status": 503,
        }
    ]
    assert help_env == []


def test_the_prompt_lists_matching_settings_and_how_to_link_them(client, help_env):
    client.post(
        "/api/ai/help/chat",
        json={"message": "How do I change the background animation?"},
    )
    system = help_env[0]["system"]
    assert "[[setting:ID]]" in system and "[[set:ID=VALUE]]" in system
    assert "- background-effect: Background animation (Appearance) [change: " in system
    assert "- download: Download (/download)" in system  # the administrator's pages
    assert "[[download:URL]]" in system


def test_members_get_only_their_links_and_actions(member_client, help_env):
    member_client.post(
        "/api/ai/help/chat", json={"message": "AI provider and the trash bin"}
    )
    system = help_env[0]["system"]
    assert "ai-provider:" not in system  # the administrator's
    assert "- trash:" not in system  # needs delete_videos, off by default
    assert "[[download:URL]]" in system  # members may download by default


def test_the_assistant_uses_its_own_model(client, help_env, monkeypatch):
    from app.services.ai import help_model

    monkeypatch.setattr(help_model, "assistant_model", lambda: "strong-m")
    client.post("/api/ai/help/chat", json={"message": "hi"})
    call = help_env[0]
    assert call["model"] == "strong-m"
    assert call["num_predict"] == 2048
    assert "You run on strong-m" in call["system"]


def test_user_data_is_sent_only_when_allowed(client, help_env, add_video):
    add_video(title="Sourdough basics", channel="Bakery")
    body = {"message": "how many channels are in my library?"}
    client.post("/api/ai/help/chat", json=body)
    client.post("/api/ai/help/chat", json={**body, "data_consent": "cloud"})
    without, with_data = (call["system"] for call in help_env)
    assert "Library: 1 videos, 1 channels" not in without
    assert "they have not turned on Use my data" in without
    assert "Library: 1 videos, 1 channels" in with_data
    assert "The user lets you read their downloads" in with_data


def test_with_the_users_data_the_model_knows_what_day_it_is(
    client, help_env, monkeypatch
):
    """The data is dated ("FAILED 2026-05-29"): without today's date models
    could not tell what "yesterday" or "last week" was, and said so."""
    from datetime import UTC, datetime

    monkeypatch.setattr(
        help_chat, "utcnow", lambda: datetime(2026, 6, 1, 23, 30, tzinfo=UTC)
    )
    body = {"message": "what did I watch yesterday?"}
    client.post("/api/ai/help/chat", json={**body, "data_consent": "cloud"})
    client.post("/api/ai/help/chat", json=body)
    with_data, without = (call["system"] for call in help_env)
    assert "Today is 2026-06-01" in with_data
    assert "Today is" not in without


def test_a_question_that_looks_nothing_up_says_so(client, help_env, add_video):
    # With nothing to go on, a model had listed made-up videos ("[[video|12345]]").
    add_video(title="Sourdough basics", channel="Bakery")
    body = {"message": "how do I change my password?", "data_consent": "cloud"}
    client.post("/api/ai/help/chat", json=body)
    system = help_env[0]["system"]
    assert "The user's data: nothing was looked up for this question." in system
    assert "never guess or make up their videos" in system
    assert "Sourdough" not in system


def test_css_questions_get_the_reference_and_the_users_css(
    client, help_env, index, admin_user, session
):
    from app.services import user_settings

    (index.root / "docs" / "settings").mkdir()
    (index.root / "docs" / "settings" / "custom-css.md").write_text(
        "# Custom CSS\n\nIntro.\n\n## CSS variables\n\n--accent is the accent.\n\n"
        "## Saved themes\n\nNot needed.\n"
    )
    user_settings.save_ui(
        session, admin_user.id, {"custom_css": ".ui-card{}", "custom_css_enabled": True}
    )
    client.post("/api/ai/help/chat", json={"message": "write css for rounder cards"})
    system = help_env[0]["system"]
    assert "--accent is the accent." in system and "Not needed." not in system
    assert "The user's custom CSS (on):\n```css\n.ui-card{}\n```" in system
    client.post("/api/ai/help/chat", json={"message": "rounder cards"})
    assert "custom CSS (on)" not in help_env[1]["system"]


def test_css_answers_know_the_base_path(client, help_env, monkeypatch):
    from app import config

    question = {"message": "write css with my background picture"}
    client.post("/api/ai/help/chat", json=question)
    monkeypatch.setattr(config, "BASE_PATH", "/horde")
    client.post("/api/ai/help/chat", json=question)
    root, under = (call["system"] for call in help_env)
    assert "served at the path" not in root
    assert "url(/horde/api/backgrounds/...)" in under


def test_local_consent_does_not_cover_a_cloud_provider(
    client, help_env, add_video, monkeypatch
):
    from app.services.ai.provider import Connection

    add_video(title="Sourdough basics", channel="Bakery")
    body = {"message": "how many channels are in my library?", "data_consent": "local"}
    for url in ("https://openrouter.ai/api/v1", "http://192.168.1.5:11434/v1"):
        monkeypatch.setattr(help_chat, "chat_connection", lambda u=url: Connection(u))
        client.post("/api/ai/help/chat", json=body)
    cloud, local = (call["system"] for call in help_env)
    assert "Library: 1 videos" not in cloud
    assert "Library: 1 videos" in local


def test_local_consent_does_not_cover_an_ollama_cloud_model(
    client, help_env, add_video, monkeypatch
):
    from app.services.ai import help_model
    from app.services.ai.provider import Connection

    add_video(title="Sourdough basics", channel="Bakery")
    monkeypatch.setattr(
        help_chat, "chat_connection", lambda: Connection("http://ollama:11434/v1")
    )
    body = {"message": "how many channels are in my library?", "data_consent": "local"}
    for model in ("gpt-oss:120b-cloud", "llama3.2:3b"):
        monkeypatch.setattr(help_model, "assistant_model", lambda m=model: m)
        client.post("/api/ai/help/chat", json=body)
    cloud, local = (call["system"] for call in help_env)
    # The local Ollama passes cloud-tagged models on to ollama.com.
    assert "Library: 1 videos" not in cloud
    assert "Library: 1 videos" in local


def test_the_users_css_only_goes_with_a_css_question(
    client, help_env, admin_user, session
):
    from app.services import user_settings

    user_settings.save_ui(session, admin_user.id, {"custom_css": ".mine{}"})
    client.post("/api/ai/help/chat", json={"message": "what loading styles are there"})
    client.post("/api/ai/help/chat", json={"message": "fix my css"})
    assert ".mine{}" not in help_env[0]["system"]
    assert ".mine{}" in help_env[1]["system"]


@pytest.fixture
def no_ai_index(monkeypatch, index, app):
    """The small tree, with no AI provider at all."""
    monkeypatch.setattr(help_chat, "help_index", lambda: index)
    monkeypatch.setattr(
        help_chat, "llm_features_allowed", lambda: (False, "No AI provider is set up")
    )
    return index


def test_help_search_answers_from_the_docs_without_ai(client, no_ai_index):
    resp = client.get(
        "/api/ai/help/search", params={"q": "How do I pick a quality preset?"}
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["sources"][0] == {
        "path": "docs/guides/downloads.md",
        "title": "Downloads › Quality presets",
        "url": "/wiki/guides/downloads/",
    }
    answer = body["answer"]
    assert answer.startswith("AI is not set up on this server")
    assert (
        "- [Downloads › Quality presets](/wiki/guides/downloads/): Pick a quality "
        "preset such as 1080p before you queue a download." in answer
    )
    # Source code is for the chat model, not a reader without one.
    assert "Download.tsx" not in answer
    assert "[[setting:ai-provider]]" in answer


def test_help_search_works_for_members_without_the_ai_permission(
    app, init_db, admin_user, no_ai_index
):
    from fastapi.testclient import TestClient
    from sqlmodel import Session

    from app.services.auth import accounts

    with Session(init_db["engine"]) as s:
        user = accounts.create_user(s, "noai", "member-password", granted=[])
        token = accounts.start_session(s, user)
    with TestClient(app, cookies={accounts.SESSION_COOKIE: token}) as c:
        resp = c.get("/api/ai/help/search", params={"q": "disk full"})
    assert resp.status_code == 200
    body = resp.json()
    assert "administrator can turn on AI" in body["answer"]
    assert "[[setting:ai-provider]]" not in body["answer"]
    assert body["sources"][0]["url"] == "/wiki/guides/downloads/"


def test_help_search_for_a_member_without_ai_on_a_server_with_ai(
    app, init_db, admin_user, index, monkeypatch
):
    from fastapi.testclient import TestClient
    from sqlmodel import Session

    from app.services.auth import accounts

    monkeypatch.setattr(help_chat, "help_index", lambda: index)
    monkeypatch.setattr(help_chat, "llm_features_allowed", lambda: (True, None))
    with Session(init_db["engine"]) as s:
        user = accounts.create_user(s, "noai2", "member-password", granted=[])
        token = accounts.start_session(s, user)
    with TestClient(app, cookies={accounts.SESSION_COOKIE: token}) as c:
        answer = c.get("/api/ai/help/search", params={"q": "presets"}).json()["answer"]
    assert answer.startswith("Your account does not use AI here")
    assert "AI permission" in answer


# --- Ask's channels and current setting values -------------------------------


def _ltt_video(add_video):
    return add_video(
        title="RTX 5090 review",
        channel="Linus Tech Tips",
        channel_url="https://www.youtube.com/@LinusTechTips",
    )


def test_a_channel_that_is_not_indexed_is_named_with_its_videos(
    client, help_env, add_video
):
    # Live, Ask had answered "what does ltt say about the rtx 5090" by asking
    # which data to use, and "is the ltt channel indexed?" with "I can't check".
    video = _ltt_video(add_video)
    body = {"message": "what does ltt say about the rtx 5090", "data_consent": "cloud"}
    client.post("/api/ai/help/chat", json=body)
    system = help_env[0]["system"]
    assert "- none: no channel is indexed yet" in system
    assert "Linus Tech Tips is not indexed for Ask; the library has 1 of its" in system
    assert f'#{video.id} "RTX 5090 review"' in system
    assert "[[setting:ask-channels]]" in system

    # Without consent: the indexing fact, not the library's videos.
    client.post("/api/ai/help/chat", json={**body, "data_consent": "off"})
    system = help_env[1]["system"]
    assert "Linus Tech Tips is not indexed for Ask." in system
    assert "RTX 5090 review" not in system


def test_indexing_questions_get_each_channels_progress(client, help_env, session):
    from app.models import KbChannel, KbChannelStatus

    session.add(
        KbChannel(
            channel_url="https://www.youtube.com/@LinusTechTips",
            channel_name="Linus Tech Tips",
            status=KbChannelStatus.indexing,
        )
    )
    session.commit()
    client.post("/api/ai/help/chat", json={"message": "is the ltt channel indexed?"})
    assert (
        "- Linus Tech Tips: indexing, 0 of 0 videos checked" in (help_env[0]["system"])
    )
    # A question that is not about Ask's channels gets none of this.
    client.post("/api/ai/help/chat", json={"message": "how do I change the theme?"})
    assert "Ask's channels" not in help_env[1]["system"]


def test_members_who_cannot_manage_ask_are_not_sent_to_its_settings(
    member_client, help_env
):
    member_client.post(
        "/api/ai/help/chat", json={"message": "which channels are indexed?"}
    )
    system = help_env[0]["system"]
    note = system.split("Ask's channels (Ask answers")[1].split("\n\n")[0]
    assert "added by an administrator" in note
    assert "[[setting:ask-channels]]" not in note


def test_server_settings_show_their_current_value(client, help_env):
    # Live, "turn on ai video chat" offered to turn on a setting already on.
    from app.services import app_settings

    app_settings.save({"ai": {"ai_chat": True}})
    client.post("/api/ai/help/chat", json={"message": "turn on ai video chat"})
    system = help_env[0]["system"]
    assert "- ai-video-chat: AI video chat (Ai) [change: true|false; now: true]" in (
        system
    )


def test_personal_settings_show_their_current_value(
    client, help_env, admin_user, session
):
    # Live, "is sponsorblock on" was answered with "I didn't look at your
    # settings, ask me to check": the value was never sent.
    from app.services import user_settings

    client.post("/api/ai/help/chat", json={"message": "is sponsorblock on"})
    system = help_env[0]["system"]
    line = system.split("- sponsorblock:")[-1].split("\n")[0]
    assert "now: the default (never changed)" in line
    assert "never say you did not look" in system

    user_settings.save_ui(session, admin_user.id, {"sponsor_block_enabled": False})
    client.post("/api/ai/help/chat", json={"message": "is sponsorblock on"})
    line = help_env[1]["system"].split("- sponsorblock:")[-1].split("\n")[0]
    assert "[change: true|false; now: false]" in line
