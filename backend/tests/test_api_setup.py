"""Factory reset: keep vs erase media, and settings restore."""

import json
from datetime import UTC, datetime

from sqlalchemy import text

from app.models import (
    AiCategory,
    AiJob,
    AiJobKind,
    AskMessage,
    AskThread,
    ChannelAutodownload,
    ChannelCatalog,
    ChannelCatalogEmbedding,
    ChannelCatalogSkip,
    ChannelCatalogVideo,
    DownloadJob,
    KbChannel,
    KbChunk,
    KbChunkVector,
    KbVideo,
    OpenRouterUsage,
    Playlist,
    PlaylistItem,
    TrashEntry,
    UserVideoState,
    UserWatchTime,
    VideoAiChatMessage,
    VideoAiMeta,
    VideoComment,
    VideoCommentState,
    VideoEmbedding,
)
from app.services import app_settings as settings_svc

#: What "erase media" promises to empty: the library and everything derived from it.
LIBRARY_TABLES = (
    "videos",
    "playlists",
    "playlist_items",
    "video_ai_meta",
    "video_embeddings",
    "video_ai_chat_messages",
    "video_comments",
    "video_comment_state",
    "user_video_state",
    "user_watch_time",
    "trash_entries",
    "ai_categories",
    "channel_catalogs",
    "channel_catalog_videos",
    "channel_catalog_embeddings",
    "channel_catalog_skips",
    "channel_autodownloads",
    "kb_channels",
    "kb_videos",
    "kb_chunks",
    "kb_chunk_vectors",
    "ask_threads",
    "ask_messages",
)
#: What every reset empties: queued work, the cost ledger, per-user preferences.
WORK_TABLES = ("download_jobs", "ai_jobs", "openrouter_usage", "user_settings")


def _counts(session, tables) -> dict[str, int]:
    return {
        name: session.execute(text(f"SELECT count(*) FROM {name}")).scalar()  # noqa: S608 - fixed table names from the tuples above
        for name in tables
    }


def test_reset_keep_media(client, add_video, session, tmp_dirs):
    video = add_video(write_file=True)
    playlist = Playlist(name="Keep me")
    session.add(playlist)
    session.commit()
    session.refresh(playlist)
    session.add(PlaylistItem(playlist_id=playlist.id, video_id=video.id, position=0))
    session.commit()
    media = tmp_dirs["downloads"] / video.file_path
    assert media.exists()

    settings_svc.save(
        {"ui": {"theme": "oled"}, "ai": {"enabled": False}, "setup_completed": True}
    )

    resp = client.post(
        "/api/setup/reset", json={"erase_media": False, "confirm": "RESET"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["setup_completed"] is False
    assert body["erased_media"] is False
    assert body["library_video_count"] == 1
    assert media.exists()

    settings = client.get("/api/settings").json()
    assert settings["setup_completed"] is False
    assert settings["ui"] == {}
    assert settings["ai"]["enabled"] is True

    videos = client.get("/api/videos").json()["items"]
    assert len(videos) == 1
    playlists = client.get("/api/playlists").json()
    assert len(playlists) == 1


def test_reset_erase_media(client, add_video, session, tmp_dirs):
    video = add_video(write_file=True)
    playlist = Playlist(name="Gone")
    session.add(playlist)
    session.commit()
    session.refresh(playlist)
    session.add(PlaylistItem(playlist_id=playlist.id, video_id=video.id, position=0))
    session.commit()

    media = tmp_dirs["downloads"] / video.file_path
    leftovers = tmp_dirs["downloads"] / "imports"
    leftovers.mkdir()
    (leftovers / "drop.mp4").write_bytes(b"x" * 32)
    fonts = tmp_dirs["data"] / "fonts"
    fonts.mkdir(parents=True, exist_ok=True)
    (fonts / "custom.woff2").write_bytes(b"font")

    settings_svc.save({"ui": {"theme": "oled"}, "setup_completed": True})

    resp = client.post(
        "/api/setup/reset", json={"erase_media": True, "confirm": "ERASE MEDIA"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["erased_media"] is True
    assert body["library_video_count"] == 0
    assert not media.exists()
    assert not leftovers.exists()
    assert list(fonts.iterdir()) == []

    settings = client.get("/api/settings").json()
    assert settings["setup_completed"] is False
    assert settings["ui"] == {}
    assert client.get("/api/videos").json()["items"] == []
    assert client.get("/api/playlists").json() == []


def test_reset_keeping_media_clears_queued_work_and_everyones_preferences(
    client, member_client, add_video, session
):
    video = add_video()
    assert (
        member_client.patch("/api/settings", json={"ui": {"theme": "nord"}}).status_code
        == 200
    )
    session.add_all(
        [
            DownloadJob(url="https://example.com/v"),
            AiJob(kind=AiJobKind.embed_video, video_id=video.id),
            OpenRouterUsage(kind="summary", cost=0.5, video_id=video.id),
        ]
    )
    session.commit()
    assert len(client.get("/api/downloads").json()) == 1

    resp = client.post(
        "/api/setup/reset", json={"erase_media": False, "confirm": "RESET"}
    )

    assert resp.status_code == 200, resp.text
    assert client.get("/api/downloads").json() == []
    assert client.get("/api/ai/jobs").json() == []
    assert member_client.get("/api/settings").json()["ui"] == {}
    assert _counts(session, WORK_TABLES) == dict.fromkeys(WORK_TABLES, 0)
    # The library itself stays.
    assert [v["id"] for v in client.get("/api/videos").json()["items"]] == [video.id]


def test_reset_erasing_media_empties_everything_derived_from_the_library(
    client, admin_user, add_video, session
):
    video = add_video(write_file=True)
    playlist = Playlist(name="Gone")
    catalog = ChannelCatalog(channel_url="https://www.youtube.com/@c")
    kb_channel = KbChannel(channel_url="https://www.youtube.com/@c")
    thread = AskThread(user_id=admin_user.id)
    session.add_all([playlist, catalog, kb_channel, thread])
    session.commit()
    catalog_video = ChannelCatalogVideo(
        catalog_id=catalog.id, yt_id="aaaaaaaaaaa", url="https://youtu.be/aaaaaaaaaaa"
    )
    kb_video = KbVideo(kb_channel_id=kb_channel.id, yt_id="aaaaaaaaaaa")
    session.add_all([catalog_video, kb_video])
    session.commit()
    chunk = KbChunk(kb_video_id=kb_video.id, kb_channel_id=kb_channel.id)
    session.add(chunk)
    session.commit()
    session.add_all(
        [
            PlaylistItem(playlist_id=playlist.id, video_id=video.id, position=0),
            VideoAiMeta(video_id=video.id),
            VideoEmbedding(video_id=video.id, vector=b"x"),
            VideoAiChatMessage(video_id=video.id, user_id=admin_user.id),
            VideoComment(video_id=video.id, comment_id="c1"),
            VideoCommentState(video_id=video.id),
            UserVideoState(user_id=admin_user.id, video_id=video.id),
            UserWatchTime(
                user_id=admin_user.id,
                video_id=video.id,
                hour_start=datetime(2026, 1, 1, tzinfo=UTC),
            ),
            TrashEntry(video_id=999, title="Old", relative_path="c/old.mp4"),
            AiCategory(name="Cooking"),
            ChannelCatalogEmbedding(catalog_video_id=catalog_video.id),
            ChannelCatalogSkip(catalog_id=catalog.id, yt_id="bbbbbbbbbbb"),
            ChannelAutodownload(channel_url="https://www.youtube.com/@c"),
            KbChunkVector(chunk_id=chunk.id),
            AskMessage(thread_id=thread.id),
            DownloadJob(url="https://example.com/v", video_id=video.id),
        ]
    )
    session.commit()
    before = _counts(session, LIBRARY_TABLES)
    assert all(before.values()), before  # every table holds a row to erase

    resp = client.post(
        "/api/setup/reset", json={"erase_media": True, "confirm": "ERASE MEDIA"}
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["library_video_count"] == 0
    assert _counts(session, LIBRARY_TABLES) == dict.fromkeys(LIBRARY_TABLES, 0)
    assert client.get("/api/downloads").json() == []


def test_reset_is_the_way_out_of_a_corrupt_settings_file(client, tmp_dirs):
    path = tmp_dirs["data"] / "app_settings.json"
    path.write_text("{")
    assert client.get("/api/settings").json()["settings_degraded"] is True

    resp = client.post(
        "/api/setup/reset", json={"erase_media": False, "confirm": "RESET"}
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["setup_completed"] is False
    assert client.get("/api/settings").json()["settings_degraded"] is False
    saved = client.patch("/api/settings", json={"progress_expiry_days": 30})
    assert saved.status_code == 200
    assert json.loads(path.read_text())["progress_expiry_days"] == 30
