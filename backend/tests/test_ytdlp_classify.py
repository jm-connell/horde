"""Tests for yt-dlp error classification and members-only helpers."""

import re

import pytest

from app.context import current
from app.services.ytdlp_common import (
    ERROR_KIND_BOT,
    ERROR_KIND_COOKIES,
    ERROR_KIND_MEMBERS,
    ERROR_KIND_POSTPROCESS,
    ERROR_KIND_POT,
    ERROR_KIND_RATE_LIMIT,
    ERROR_KIND_UNAVAILABLE,
    ERROR_KIND_UNKNOWN,
    MembersOnlyError,
    classify_ytdlp_error,
    describe_extract_target,
    http_detail_for_error,
    is_members_only_entry,
    is_members_only_message,
    youtube_extractor_args,
)


def test_members_only_message_and_error():
    assert is_members_only_message(
        "Join this channel to get access to members-only content"
    )
    assert not is_members_only_message("normal failure")
    kind, msg = classify_ytdlp_error(MembersOnlyError("locked"))
    assert kind == ERROR_KIND_MEMBERS
    assert "Members-only" in msg
    assert "anonymously" in msg


def test_describe_extract_target():
    assert (
        describe_extract_target(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            title="Never Gonna Give You Up",
            channel="Rick Astley",
        )
        == '"Never Gonna Give You Up" · Rick Astley'
    )
    assert (
        describe_extract_target("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        == "youtube.com/watch?v=dQw4w9WgXcQ"
    )
    assert (
        describe_extract_target("https://www.youtube.com/@LinusTechTips")
        == "@LinusTechTips"
    )
    assert describe_extract_target("ytsearch40:t480 mod") == 'YouTube search "t480 mod"'
    assert (
        describe_extract_target(
            "https://www.youtube.com/@LinusTechTips/search?query=paint"
        )
        == '@LinusTechTips search "paint"'
    )


def test_classify_cookies_explains_anonymous_and_names_target(monkeypatch):
    monkeypatch.setattr("app.services.ytdlp_common.cookie_configured", lambda: False)
    kind, msg = classify_ytdlp_error(
        "Login required / age-restricted",
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Secret Video",
        channel="Some Channel",
    )
    assert kind == ERROR_KIND_COOKIES
    assert "anonymously" in msg
    assert "public" in msg.lower()
    assert "Secret Video" in msg
    assert "Some Channel" in msg
    assert "On:" in msg


def test_classify_bot_pot_cookies(monkeypatch):
    monkeypatch.setattr("app.services.ytdlp_common.cookie_configured", lambda: False)
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: False
    )
    kind, _ = classify_ytdlp_error("Sign in to confirm you’re not a bot")
    assert kind == ERROR_KIND_BOT
    kind, _ = classify_ytdlp_error("PO Token required for this player")
    assert kind == ERROR_KIND_POT
    kind, msg = classify_ytdlp_error("HTTP Error 403: Forbidden")
    assert kind == ERROR_KIND_POT
    assert "403" in msg


def test_desktop_bot_check_messages_do_not_mention_docker(monkeypatch):
    monkeypatch.setattr("app.services.ytdlp_common.HORDE_RUNTIME", "desktop")
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: False
    )
    for raw, kind in (
        ("Sign in to confirm you’re not a bot", ERROR_KIND_BOT),
        ("PO Token required for this player", ERROR_KIND_POT),
        ("HTTP Error 403: Forbidden", ERROR_KIND_POT),
    ):
        got, msg = classify_ytdlp_error(raw)
        assert got == kind
        assert not re.search(
            r"compose|docker|bgutil|YTDLP_|sidecar|container", msg, re.I
        )
    _, msg = classify_ytdlp_error("Sign in to confirm you’re not a bot")
    assert "sign-in check" in msg
    monkeypatch.setattr("app.services.ytdlp_common.HORDE_RUNTIME", "server")
    _, msg = classify_ytdlp_error("Sign in to confirm you’re not a bot")
    assert "Compose bgutil-pot" in msg


def test_a_refusal_by_another_site_is_not_blamed_on_youtube():
    raw = "ERROR: [Rumble] v1: Unable to download webpage: HTTP Error 403: Forbidden"
    kind, msg = classify_ytdlp_error(raw, url="https://rumble.com/v1-a-dog.html")
    assert kind == ERROR_KIND_UNKNOWN
    assert msg.startswith("The site refused the request (HTTP 403).")
    assert not re.search(r"youtube|yt-dlp|POT", msg, re.I)
    kind, msg = classify_ytdlp_error(raw, url="https://youtu.be/dQw4w9WgXcQ")
    assert kind == ERROR_KIND_POT
    assert msg.startswith("YouTube rejected")


def test_classify_rate_unavailable_postprocess():
    kind, _ = classify_ytdlp_error("HTTP Error 429: Too Many Requests")
    assert kind == ERROR_KIND_RATE_LIMIT
    kind, _ = classify_ytdlp_error(
        "Unable to download video subtitles for 'en': HTTP Error 429: Too Many Requests"
    )
    assert kind == ERROR_KIND_RATE_LIMIT
    kind, msg = classify_ytdlp_error("Video unavailable")
    assert kind == ERROR_KIND_UNAVAILABLE
    assert "unavailable" in msg.lower()
    kind, _ = classify_ytdlp_error("ERROR: Postprocessing: Error merging")
    assert kind == ERROR_KIND_POSTPROCESS


def test_classify_empty_unknown():
    kind, msg = classify_ytdlp_error("")
    assert kind == ERROR_KIND_UNKNOWN
    assert msg == "Download failed"
    kind, msg = classify_ytdlp_error("some obscure extractor bug")
    assert kind == ERROR_KIND_UNKNOWN
    assert "obscure" in msg


def test_classify_ansi_stripped_bot(tmp_dirs, monkeypatch):
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: True
    )
    kind, msg = classify_ytdlp_error(
        "\x1b[31mSign in to confirm you’re not a bot\x1b[0m"
    )
    assert kind == ERROR_KIND_BOT
    assert "po token" in msg.lower()
    assert "does not send cookies" in msg.lower()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Sign in to confirm you’re not a bot", ERROR_KIND_BOT),
        ("PO Token required for this player", ERROR_KIND_POT),
        ("HTTP Error 403: Forbidden", ERROR_KIND_POT),
    ],
)
def test_a_refusal_with_the_provider_up_is_not_blamed_on_it(
    tmp_dirs, monkeypatch, raw, expected
):
    """People were sent to check a helper that Settings showed as connected."""
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: True
    )
    current().pot_provider_up = True
    kind, msg = classify_ytdlp_error(raw)
    assert kind == expected
    assert msg.startswith("YouTube is refusing this server for now")
    assert "try again" in msg
    assert not re.search(r"provider|sidecar|bgutil|POT\b|cookies", msg)

    # Not asked yet: nothing is claimed about it either way.
    current().pot_provider_up = None
    _, msg = classify_ytdlp_error(raw)
    assert "for now" not in msg

    current().pot_provider_up = False
    _, msg = classify_ytdlp_error(raw)
    assert "PO token provider is not answering" in msg


def test_a_provider_yt_dlp_could_not_reach_is_named(tmp_dirs, monkeypatch):
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: True
    )
    current().pot_provider_up = True  # at the last ping, up to 30 seconds ago
    _, msg = classify_ytdlp_error(
        "ERROR: [youtube] x: [pot:bgutil:http] Error reaching GET "
        "http://bgutil-pot:4416/ping: Connection refused"
    )
    assert "PO token provider is not answering" in msg


def test_a_rate_limit_says_to_wait():
    _, msg = classify_ytdlp_error("HTTP Error 429: Too Many Requests")
    assert msg == (
        "The site is refusing this server for now (too many requests). "
        "Wait a while, then try again."
    )


def test_http_detail_for_error_shape(tmp_dirs, monkeypatch):
    monkeypatch.setattr(
        "app.services.ytdlp_common.pot_provider_configured", lambda: True
    )
    detail = http_detail_for_error("PO token missing", prefix="Preview failed")
    assert detail["error_kind"] == ERROR_KIND_POT
    assert detail["message"].startswith("Preview failed:")


def test_is_members_only_entry():
    assert is_members_only_entry({"availability": "subscriber_only"})
    assert is_members_only_entry({"title": "[Members only] Hangout"})
    assert not is_members_only_entry(
        {"title": "Public video", "availability": "public"}
    )
    assert not is_members_only_entry(None)


def test_is_age_restricted_entry():
    from app.services.ytdlp_common import is_age_restricted_entry

    assert is_age_restricted_entry({"availability": "age_restricted"})
    assert is_age_restricted_entry({"age_limit": 18})
    assert not is_age_restricted_entry({"availability": "public", "age_limit": 0})
    assert not is_age_restricted_entry({"title": "Public video"})
    assert not is_age_restricted_entry(None)


def test_catalog_skip_message_names_target():
    from app.services.ytdlp_common import catalog_skip_message

    msg = catalog_skip_message(
        ERROR_KIND_COOKIES,
        url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        title="Secret Video",
        channel="karrigan",
    )
    assert msg.startswith("Age-restricted / private:")
    assert "skipped" in msg
    assert "continued listing" in msg
    assert "Secret Video" in msg
    assert "karrigan" in msg


def test_youtube_extractor_args_excludes_android_vr(monkeypatch):
    monkeypatch.setattr("app.services.ytdlp_common.YTDLP_POT_BASE_URL", "")
    args = youtube_extractor_args()
    clients = args["youtube"]["player_client"]
    assert "default" in clients
    assert "-android_vr" in clients
    assert "android_vr" not in clients
    assert args["youtubetab"]["approximate_date"] == ["true"]
    assert "youtubepot-bgutilhttp" not in args


def test_youtube_extractor_args_includes_bgutil(monkeypatch):
    monkeypatch.setattr(
        "app.services.ytdlp_common.YTDLP_POT_BASE_URL",
        "http://bgutil-pot:4416",
    )
    args = youtube_extractor_args()
    assert args["youtubepot-bgutilhttp"]["base_url"] == ["http://bgutil-pot:4416"]


_PROXY_FAILURE = (
    "ERROR: [youtube] dQw4w9WgXcQ: Unable to download API page: <urlopen error "
    "Tunnel connection failed: 403 Forbidden> (caused by ProxyError('<urlopen "
    "error Tunnel connection failed: 403 Forbidden>')); please report this "
    "issue on https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the "
    "appropriate issue template. Confirm you are on the latest version using "
    "yt-dlp -U"
)


def test_network_failures_say_the_server_cannot_reach_the_site():
    from app.services.ytdlp_common import ERROR_KIND_NETWORK

    for raw in (
        _PROXY_FAILURE,
        "ERROR: Unable to download webpage: <urlopen error [Errno -3] "
        "Temporary failure in name resolution>",
        "ERROR: Unable to download webpage: <urlopen error [Errno 111] "
        "Connection refused>",
        "ERROR: [generic] Unable to download webpage: The read operation timed out",
        "ERROR: Unable to download webpage: <urlopen error [Errno 101] "
        "Network is unreachable>",
    ):
        kind, msg = classify_ytdlp_error(raw)
        assert kind == ERROR_KIND_NETWORK, raw
        assert "could not reach" in msg
        assert "github.com/yt-dlp" not in msg


def test_unknown_failures_drop_ytdlps_report_this_boilerplate():
    kind, msg = classify_ytdlp_error(
        "ERROR: [weird] abc: Something odd happened; please report this issue "
        "on https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the "
        "appropriate issue template. Confirm you are on the latest version "
        "using yt-dlp -U"
    )
    assert kind == ERROR_KIND_UNKNOWN
    assert "Something odd happened" in msg
    assert "report this issue" not in msg
    assert "yt-dlp -U" not in msg


def test_youtube_specific_kinds_win_over_a_wrapped_connection_error():
    from app.services.ytdlp_common import ERROR_KIND_NETWORK

    for raw, kind in (
        (
            "ERROR: [youtube] x: [pot:bgutil:http] Error reaching GET "
            "http://bgutil-pot:4416/ping: Connection refused",
            ERROR_KIND_POT,
        ),
        (
            "ERROR: [youtube] x: Sign in to confirm you're not a bot. "
            "Connection reset by peer",
            ERROR_KIND_BOT,
        ),
        (
            "ERROR: HTTP Error 429: Too Many Requests; read operation timed out",
            ERROR_KIND_RATE_LIMIT,
        ),
        (
            "ERROR: [youtube] x: Video unavailable; Connection timed out",
            ERROR_KIND_UNAVAILABLE,
        ),
    ):
        assert classify_ytdlp_error(raw)[0] == kind, raw
        assert kind != ERROR_KIND_NETWORK
    # A bare "timed out" is not a network failure.
    assert classify_ytdlp_error("ERROR: ffmpeg transcode timed out")[0] != (
        ERROR_KIND_NETWORK
    )


def test_a_cut_off_report_footer_keeps_what_follows():
    _, msg = classify_ytdlp_error(
        "ERROR: [weird] Odd; please report this issue on "
        "https://github.com/yt-dlp/yt-dlp/issues?q= then later: details kept"
    )
    assert "details kept" in msg
    assert "report this issue" not in msg
