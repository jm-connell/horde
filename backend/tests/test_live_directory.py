"""LiveDirectory bookkeeping and the background poll pass (no network)."""

from __future__ import annotations

import time

import pytest

from app.models import ChannelFollow
from app.services import follows, notifications
from app.services.live import directory as live_dir
from app.services.live import memory
from app.services.live.directory import LiveCheck, LiveDirectory, poll_due_channels
from app.services.live.page import LiveBroadcast
from app.services.url_safety import UnsafeUrlError, UrlFetchError

A = "https://youtube.com/@alpha"
B = "https://youtube.com/@bravo"
C = "https://youtube.com/@charlie"


def _b(video_id: str = "aaaaaaaaaaa", channel: str | None = "Chan") -> LiveBroadcast:
    return LiveBroadcast(video_id, "t", channel, None, 5, None)


def _no_stop(_seconds: float) -> bool:
    return False


def _follow(session, user, url: str, name: str | None = None, followed: bool = True):
    session.add(
        ChannelFollow(
            user_id=user.id, channel_url=url, channel_name=name, followed=followed
        )
    )
    session.commit()


def _poll(directory: LiveDirectory, *, interval: float = 60.0, sleep=_no_stop):
    """A pass while the first administrator (the ``admin_user`` fixture) looks."""
    directory.look(1)
    poll_due_channels(directory, sleep, interval=interval, spacing=0.0)


def _never_live(seen: list[str]):
    """A ``check_channel`` that notes who was asked about and finds nobody live."""

    def check(url: str) -> LiveCheck:
        seen.append(url)
        return LiveCheck(None, last_live_at=0.0)

    return check


def test_poll_records_live_and_not_live(session, admin_user, monkeypatch):
    _follow(session, admin_user, A, "Alpha")
    _follow(session, admin_user, B, "Bravo")
    answers = {A: _b("aaaaaaaaaaa", "Alpha Live"), B: None}
    monkeypatch.setattr(live_dir, "check_channel", lambda url: LiveCheck(answers[url]))
    d = LiveDirectory()
    _poll(d)
    sa, sb = d.get(A), d.get(B)
    assert sa is not None and sa.broadcast is not None
    assert sa.channel_name == "Alpha Live"  # the broadcast's name wins
    assert sb is not None and sb.broadcast is None and sb.channel_name == "Bravo"
    assert [s.channel_url for s in d.live()] == [A]


def test_unfollowed_rows_are_not_polled(session, admin_user, monkeypatch):
    _follow(session, admin_user, A)
    _follow(session, admin_user, B, followed=False)
    seen: list[str] = []
    monkeypatch.setattr(live_dir, "check_channel", _never_live(seen))
    _poll(LiveDirectory())
    assert seen == [A]


def test_recently_checked_channels_are_skipped(session, admin_user, monkeypatch):
    _follow(session, admin_user, A)
    _follow(session, admin_user, B)
    seen: list[str] = []
    monkeypatch.setattr(live_dir, "check_channel", _never_live(seen))
    d = LiveDirectory()
    d.record(A, None, None)  # just checked
    _poll(d, interval=3600)
    assert seen == [B]
    seen.clear()
    _poll(d, interval=3600)
    assert seen == []


def test_due_orders_never_checked_then_oldest(monkeypatch):
    now = 10_000.0
    monkeypatch.setattr(time, "time", lambda: now)
    d = LiveDirectory()
    monkeypatch.setattr(time, "time", lambda: now - 500)
    d.record(A, None, None)
    monkeypatch.setattr(time, "time", lambda: now - 900)
    d.record(B, None, None)
    monkeypatch.setattr(time, "time", lambda: now - 10)
    d.record("https://youtube.com/@fresh", None, None)
    monkeypatch.setattr(time, "time", lambda: now)
    targets = {
        A: None,
        B: None,
        C: None,
        "https://youtube.com/@fresh": None,
    }
    assert d.due(targets, 100) == [C, B, A]
    assert d.due(targets, 1000) == [C]


def test_429_pauses_and_stops_the_pass(session, admin_user, monkeypatch):
    for url in (A, B, C):
        _follow(session, admin_user, url)
    seen: list[str] = []

    def check(url: str):
        seen.append(url)
        raise UrlFetchError("Server answered 429")

    monkeypatch.setattr(live_dir, "check_channel", check)
    d = LiveDirectory()
    before = time.time()
    _poll(d)
    assert len(seen) == 1
    assert d.paused_until >= before + live_dir.RATE_LIMIT_BACKOFF_SEC - 1
    # While paused, nothing is checked.
    _poll(d)
    assert len(seen) == 1


def test_other_failures_keep_the_previous_broadcast(session, admin_user, monkeypatch):
    _follow(session, admin_user, A, "Alpha")
    _follow(session, admin_user, B, "Bravo")
    d = LiveDirectory()
    d.record(A, "Alpha", _b())
    old = d.get(A)
    assert old is not None

    def check(url: str):
        if url == A:
            raise UrlFetchError("Server answered 500")
        raise UnsafeUrlError("nope")

    monkeypatch.setattr(live_dir, "check_channel", check)
    monkeypatch.setattr(time, "time", lambda: old.checked_at + 1000)
    _poll(d, interval=10)
    kept = d.get(A)
    assert kept is not None and kept.broadcast == old.broadcast
    assert kept.checked_at > old.checked_at
    assert kept.confirmed_at == old.confirmed_at
    failed_new = d.get(B)
    assert failed_new is not None and failed_new.broadcast is None
    assert failed_new.channel_name == "Bravo"
    assert d.paused_until == 0.0


def test_unexpected_errors_are_recorded_and_the_pass_goes_on(
    session, admin_user, monkeypatch
):
    _follow(session, admin_user, A)
    _follow(session, admin_user, B)
    seen: list[str] = []

    def check(url: str):
        seen.append(url)
        raise RuntimeError("boom")

    monkeypatch.setattr(live_dir, "check_channel", check)
    d = LiveDirectory()
    _poll(d)
    assert sorted(seen) == [A, B]
    assert d.get(A) is not None and d.get(B) is not None


def test_sleep_returning_true_stops_the_pass(session, admin_user, monkeypatch):
    for url in (A, B):
        _follow(session, admin_user, url)
    seen: list[str] = []
    monkeypatch.setattr(live_dir, "check_channel", _never_live(seen))
    d = LiveDirectory()
    _poll(d, sleep=lambda _s: True)
    assert len(seen) == 1


def test_retain_drops_unfollowed_channels(session, admin_user, monkeypatch):
    _follow(session, admin_user, A)
    monkeypatch.setattr(live_dir, "check_channel", _never_live([]))
    d = LiveDirectory()
    d.record(B, None, _b())
    d.record(A, None, None)
    _poll(d, interval=3600)
    assert d.get(B) is None
    assert d.get(A) is not None


def test_check_channel_uses_ytdlp_when_page_unreadable(monkeypatch):
    from app.services.live.page import LivePageUnreadable

    monkeypatch.setattr(live_dir, "fetch_live_page", lambda url: "<html>")

    def unreadable(_html: str):
        raise LivePageUnreadable("abcdefghijk")

    monkeypatch.setattr(live_dir, "parse_live_page", unreadable)
    seen: list[str] = []

    def confirm(video_id: str):
        seen.append(video_id)
        return _b(video_id)

    monkeypatch.setattr(live_dir, "_confirm_with_ytdlp", confirm)
    got = live_dir.check_channel(A)
    assert seen == ["abcdefghijk"]
    assert got.broadcast is not None and got.broadcast.video_id == "abcdefghijk"


def test_live_channels_are_rechecked_first(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = LiveDirectory()
    d.record("https://youtube.com/@old", None, None)
    d.record("https://youtube.com/@live", None, _b())
    targets = {
        "https://youtube.com/@new": None,
        "https://youtube.com/@old": None,
        "https://youtube.com/@live": None,
    }
    now[0] += 60
    assert d.due(targets, 60)[0] == "https://youtube.com/@live"


def test_nothing_is_checked_while_nobody_looks(session, admin_user, monkeypatch):
    _follow(session, admin_user, A)
    seen: list[str] = []
    monkeypatch.setattr(live_dir, "check_channel", _never_live(seen))
    d = LiveDirectory()
    poll_due_channels(d, _no_stop, interval=60, spacing=0.0)
    assert seen == []

    assert d.look(admin_user.id) is True  # the first look starts the checks
    assert d.look(admin_user.id) is False
    poll_due_channels(d, _no_stop, interval=60, spacing=0.0)
    assert seen == [A]

    # They closed Horde: no more checks a few minutes later.
    later = time.time() + live_dir.LOOKING_SEC + 60
    monkeypatch.setattr(time, "time", lambda: later)
    poll_due_channels(d, _no_stop, interval=60, spacing=0.0)
    assert seen == [A]


def test_only_what_the_people_looking_want_to_see_is_checked(
    session, admin_user, member_user, monkeypatch
):
    _follow(session, admin_user, A)
    _follow(session, admin_user, B)
    follows.set_hide_live(session, admin_user.id, B, True)
    _follow(session, member_user, C)
    seen: list[str] = []
    monkeypatch.setattr(live_dir, "check_channel", _never_live(seen))
    d = LiveDirectory()
    d.look(admin_user.id)
    poll_due_channels(d, _no_stop, interval=60, spacing=0.0)
    assert seen == [A]
    d.look(member_user.id)
    poll_due_channels(d, _no_stop, interval=60, spacing=0.0)
    assert seen == [A, C]


def _notify_when_live() -> None:
    notifications.targets.create_target(
        {
            "name": "Phone",
            "kind": "webhook",
            "url": "https://example.com/hook",
            "enabled": True,
            "events": [notifications.events.CHANNEL_LIVE],
        }
    )


def test_a_went_live_notification_keeps_the_checks_going(
    session, admin_user, monkeypatch
):
    """Nobody has Horde open, and somebody asked to be told."""
    _follow(session, admin_user, A)
    told: list[str] = []
    monkeypatch.setattr(
        notifications, "emit", lambda _event, payload, **_k: told.append(payload)
    )
    live: list[LiveBroadcast | None] = [None]
    monkeypatch.setattr(
        live_dir, "check_channel", lambda url: LiveCheck(live[0], last_live_at=0.0)
    )
    d = LiveDirectory()
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])

    def poll_later() -> None:
        now[0] += 600
        poll_due_channels(d, _no_stop, interval=60, spacing=0.0)

    d.record(A, None, None, 0.0)  # from when somebody last looked
    _notify_when_live()
    live[0] = _b()
    poll_later()
    # Live already when the notification was turned on: not news.
    assert d.live() and told == []
    live[0] = None
    poll_later()
    live[0] = _b("bbbbbbbbbbb")
    poll_later()
    assert [p["video_id"] for p in told] == ["bbbbbbbbbbb"]


def test_channels_that_stream_are_checked_often_and_the_rest_rarely(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    day = 86_400
    d = LiveDirectory()
    urls = {
        "yesterday": now[0] - day,
        "weeks": now[0] - 28 * day,
        "months": now[0] - 60 * day,
        "never": 0.0,
        "unknown": None,
    }
    for name, last in urls.items():
        d.record(name, None, None, last)
    targets = dict.fromkeys(urls)
    now[0] += 299
    assert d.due(targets, 300) == []
    now[0] += 1
    assert set(d.due(targets, 300)) == {"yesterday", "weeks", "unknown"}
    now[0] += live_dir.RARE_POLL_SEC
    assert set(d.due(targets, 300)) == set(urls)
    # A channel YouTube has no more is one of the rare ones.
    d.record_failure("gone", None, gone=True)
    now[0] += 300
    assert "gone" not in d.due({"gone": None}, 300)
    # Somebody who asked for rarer checks than that gets them for all.
    assert d.due(targets, 10 * day) == []


def test_a_rare_channel_that_goes_live_is_checked_often_from_then_on(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = LiveDirectory()
    d.record(A, None, _b())
    now[0] += 300
    d.record(A, None, None, None)  # over, on a page that does not say when
    now[0] += 300
    assert d.due({A: None}, 300) == [A]


def test_live_channels_are_rechecked_during_a_long_pass(
    session, admin_user, monkeypatch
):
    """A thousand channels take most of an hour: what is live must not drop off
    the list, or stay on it, for that long."""
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    for n in range(40):
        _follow(session, admin_user, f"https://youtube.com/@many{n:02d}")
    _follow(session, admin_user, A)
    checked: list[str] = []

    def check(url: str) -> LiveCheck:
        checked.append(url)
        now[0] += 30
        return LiveCheck(_b() if url == A else None, last_live_at=0.0)

    monkeypatch.setattr(live_dir, "check_channel", check)
    d = LiveDirectory()
    d.record(A, None, _b())
    while len(set(checked)) < 41:
        _poll(d, interval=300)
    gaps = [i for i, url in enumerate(checked) if url == A]
    assert len(gaps) >= 3
    assert all(b - a <= 12 for a, b in zip(gaps, gaps[1:], strict=False))


def test_what_was_seen_counts_more_than_a_page_that_says_less(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = LiveDirectory()
    d.record(A, None, _b())
    now[0] += 300
    d.record(A, None, None, 0.0)  # the past stream was taken down
    d.record(B, None, _b())
    d.record_failure(B, None, gone=True)  # one 404 while it is live
    now[0] += 300
    assert set(d.due({A: None, B: None}, 300)) == {A, B}


def test_the_page_is_told_to_ask_again_soon_only_when_that_helps(monkeypatch):
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = LiveDirectory()
    assert d.catching_up({A}, 300)  # never checked, as after an import
    d.record(A, None, None, now[0] - 86_400)
    d.record(B, None, None, 0.0)
    now[0] += 330  # due, as it is every five minutes
    assert d.due({A: None}, 300) and not d.catching_up({A, B}, 300)
    now[0] += 3600
    assert d.catching_up({A, B}, 300)
    assert not d.catching_up({B}, 300)


def test_what_was_learned_outlives_a_restart(init_db, monkeypatch):
    """The channels that stream are still the first to be checked."""
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    before = LiveDirectory()
    before.record(A, "Alpha", None, 0.0)
    before.record(B, "Bravo", _b())
    memory.save(before)

    now[0] += 3600
    after = LiveDirectory()
    memory.load(after)
    assert after.live() == []  # an hour ago is not now
    assert after.due({A: None, B: None}, 300) == [B]
    assert after.catching_up({A, B}, 300)

    memory.path().write_text("[broken", encoding="utf-8")
    memory.load(LiveDirectory())  # no harm done


def test_a_channel_page_can_be_the_first_to_see_a_broadcast(
    client, session, admin_user, monkeypatch
):
    """Somebody opens the channel before the next check: the others are told."""
    told: list[str] = []
    monkeypatch.setattr(
        notifications,
        "emit",
        lambda _event, payload, **_k: told.append(payload["channel_url"]),
    )
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = client.app.state.ctx.live.directory
    d.announcing_since = now[0]
    _follow(session, admin_user, A)
    d.record(A, None, None, 0.0)
    d.record(B, None, None, 0.0)
    now[0] += 3600
    monkeypatch.setattr("app.api.live.check_channel", lambda url: LiveCheck(_b()))
    monkeypatch.setattr("app.api.live.also_live", lambda *_a: ())
    for url in (A, B):  # nobody follows B
        client.get("/api/live/channel", params={"url": url})
    assert told == [A]


@pytest.mark.parametrize("interval", [30, 300, 1800, 86_400])
def test_a_live_channel_is_confirmed_whatever_the_interval(interval, monkeypatch):
    """With ``HORDE_LIVE_POLL_SEC=1800`` it was off the list for ten minutes of every
    thirty. Nor may it stay listed for a day once it is over."""
    now = [1_000_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    d = LiveDirectory()
    d.record(A, None, _b())
    while not d.due({A: None}, interval):
        now[0] += 10
    assert d.live(), "dropped before it was due again"
    assert now[0] - 1_000_000_000.0 <= live_dir.STALE_LIVE_SEC
