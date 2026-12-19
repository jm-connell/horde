"""Password hashing, login throttling, signed media tokens and account rules."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.models import UserSession, UserSettings, UserVideoState
from app.services.auth import accounts, media_token, passwords
from app.services.auth.limiter import (
    ADDRESS_FREE_ATTEMPTS,
    DAILY_CEILING,
    DAILY_SLOWDOWN_SEC,
    DAILY_WINDOW_SEC,
    FREE_ATTEMPTS,
    LoginLimiter,
)
from tests.limiter_probe import record_failure, record_success, retry_after

# --- passwords ---------------------------------------------------------------


def test_default_scrypt_parameters_and_format():
    assert passwords.ScryptParams() == passwords.ScryptParams(
        n=2**15, r=8, p=1, dklen=64
    )
    stored = passwords.hash_password("correct horse", passwords.ScryptParams())
    scheme, n, r, p, salt, digest = stored.split("$")
    assert (scheme, n, r, p) == ("scrypt", str(2**15), "8", "1")
    assert salt and digest
    assert passwords.verify_password("correct horse", stored)
    assert not passwords.verify_password("correct horsf", stored)


def test_verify_rejects_malformed_and_oversized_hashes():
    assert not passwords.verify_password("x", "plaintext")
    assert not passwords.verify_password("x", "scrypt$3$8$1$AAAA$AAAA")
    assert not passwords.verify_password("x", f"scrypt${2**30}$8$1$AAAA$AAAA")


def test_old_parameters_still_verify_and_ask_for_rehash():
    old = passwords.hash_password("hunter2hunter2", passwords.ScryptParams(n=2**4))
    assert passwords.verify_password("hunter2hunter2", old)
    assert passwords.needs_rehash(old) == (
        passwords.ScryptParams(n=2**4) != passwords.CURRENT_PARAMS
    )
    assert passwords.needs_rehash(
        passwords.hash_password("x", passwords.ScryptParams(n=2**5))
    )


def test_password_policy_rejects_an_oversized_password():
    """The empty one goes through the API in ``test_auth_api.py``."""
    with pytest.raises(passwords.PasswordPolicyError):
        passwords.validate_password("x" * 2000)


# --- limiter -----------------------------------------------------------------


def test_limiter_backs_off_exponentially_then_forgets():
    now = [1000.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    for _ in range(FREE_ATTEMPTS - 1):
        record_failure(limiter, "1.2.3.4", "alice")
    assert retry_after(limiter, "1.2.3.4", "alice") == 0
    record_failure(limiter, "1.2.3.4", "alice")
    first = retry_after(limiter, "1.2.3.4", "alice")
    assert first > 0
    assert retry_after(limiter, "1.2.3.4", "bob") == 0
    now[0] += first
    assert retry_after(limiter, "1.2.3.4", "alice") == 0
    record_failure(limiter, "1.2.3.4", "alice")
    second = retry_after(limiter, "1.2.3.4", "alice")
    assert second > first
    now[0] += second  # a success can only come once the wait is over
    record_success(limiter, "1.2.3.4", "alice")
    assert retry_after(limiter, "1.2.3.4", "alice") == 0


def test_limiter_locks_an_address_that_walks_through_usernames():
    limiter = LoginLimiter(clock=lambda: 0.0)
    for i in range(ADDRESS_FREE_ATTEMPTS):
        record_failure(limiter, "9.9.9.9", f"user{i}")
    assert retry_after(limiter, "9.9.9.9", "someone-new") > 0
    assert retry_after(limiter, "8.8.8.8", "someone-new") == 0


# --- media tokens ------------------------------------------------------------


def test_secret_key_is_created_once_with_private_mode(tmp_path):
    path = tmp_path / "secret_key"
    key = media_token.load_or_create_secret(path)
    assert len(key) == 32
    if os.name == "posix":  # Windows has no mode bits; the data folder's ACL applies
        assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert media_token.load_or_create_secret(path) == key


def test_a_media_token_signed_with_another_key_is_refused():
    """A replaced ``secret_key`` file voids every link signed with the old one."""
    now = datetime(2026, 1, 1, tzinfo=UTC)
    token, _expires = media_token.sign(b"k" * 32, 7, 3, "e1", now)
    parsed = media_token.parse(token)
    assert parsed is not None
    assert media_token.verify(b"k" * 32, parsed, 7, "e1", now)
    assert not media_token.verify(b"z" * 32, parsed, 7, "e1", now)


@pytest.mark.parametrize(
    "token",
    [
        "garbage",
        "",
        "1.2.3",
        f"1.2.{'a' * 63}",
        f"1.2.{'A' * 64}",  # digest is lowercase hex
        f"1.2.{'a' * 63}\u00e9",  # non-ASCII must be a clean refusal, not a TypeError
        f"1.-2.{'a' * 64}",
        f"{'9' * 40}.2.{'a' * 64}",
        f" 1.2.{'a' * 64}",
    ],
)
def test_malformed_media_tokens_do_not_parse(token):
    assert media_token.parse(token) is None


def test_a_short_secret_file_is_refused_not_replaced(tmp_path):
    path = tmp_path / "secret_key"
    path.write_bytes(b"short")
    with pytest.raises(media_token.SecretKeyError):
        media_token.load_or_create_secret(path)
    assert path.read_bytes() == b"short"


# --- accounts ----------------------------------------------------------------


def test_the_first_user_is_always_an_admin_and_only_they_adopt_the_old_settings(
    session,
):
    from app.services import app_settings

    app_settings.save({"ui": {"theme": "oled"}})
    admin = accounts.create_user(session, "root", "password-one", is_admin=False)
    member = accounts.create_user(session, "kid", "password-two")
    assert admin.is_admin and not member.is_admin
    assert session.get(UserSettings, admin.id) is not None
    assert session.get(UserSettings, member.id) is None


def test_a_session_is_rewritten_only_once_five_minutes_have_passed(session):
    user = accounts.create_user(session, "root", "password-one")
    start = datetime(2026, 1, 1, tzinfo=UTC)
    token = accounts.start_session(session, user, now=start)
    row = session.exec(select(UserSession)).one()

    just_before = start + timedelta(minutes=5) - timedelta(seconds=1)
    assert accounts.resolve_session(session, token, now=just_before) is not None
    session.refresh(row)
    assert accounts.as_utc(row.last_seen_at) == start
    assert accounts.as_utc(row.expires_at) == start + accounts.SESSION_TTL

    at_five = start + timedelta(minutes=5)
    assert accounts.resolve_session(session, token, now=at_five) is not None
    session.refresh(row)
    assert accounts.as_utc(row.last_seen_at) == at_five
    assert accounts.as_utc(row.expires_at) == at_five + accounts.SESSION_TTL


def test_checking_a_session_without_touch_does_not_slide_it(session):
    user = accounts.create_user(session, "root", "password-one")
    start = datetime(2026, 1, 1, tzinfo=UTC)
    token = accounts.start_session(session, user, now=start)
    row = session.exec(select(UserSession)).one()

    later = start + timedelta(days=20)
    assert accounts.resolve_session(session, token, now=later, touch=False) is not None
    session.refresh(row)
    assert accounts.as_utc(row.expires_at) == start + accounts.SESSION_TTL


def test_last_admin_is_protected(session):
    admin = accounts.create_user(session, "root", "password-one")
    member = accounts.create_user(session, "kid", "password-two")
    with pytest.raises(accounts.LastAdmin):
        accounts.update_user(session, admin.id, is_admin=False)
    with pytest.raises(accounts.LastAdmin):
        accounts.update_user(session, admin.id, disabled=True)
    with pytest.raises(accounts.LastAdmin):
        accounts.delete_user(session, admin.id)
    accounts.update_user(session, member.id, is_admin=True)
    accounts.update_user(session, admin.id, is_admin=False)
    with pytest.raises(accounts.LastAdmin):
        accounts.delete_user(session, member.id)
    accounts.delete_user(session, admin.id)
    assert accounts.count_users(session) == 1


def test_deleting_a_member_through_the_api_removes_their_history(
    client, member_user, add_video, set_watch, session
):
    video = add_video()
    set_watch(member_user, video, 9.0)

    assert client.delete(f"/api/users/{member_user.id}").status_code == 204

    session.expire_all()
    assert session.exec(select(UserVideoState)).all() == []
    assert client.get(f"/api/videos/{video.id}").status_code == 200


# --- concurrency -------------------------------------------------------------


def _race(init_db, first, second, rounds=25):
    """Run two removals at once, ``rounds`` times, and return how many admins survive."""
    import threading

    from sqlmodel import Session

    survivors = []
    for i in range(rounds):
        with Session(init_db["engine"]) as s:
            a = accounts.create_user(s, f"a{i}", "password-one", is_admin=True)
            b = accounts.create_user(s, f"b{i}", "password-two", is_admin=True)
            # Everyone else is out of the way so a and b are the only admins.
            for u in accounts.list_users(s):
                if u.id not in (a.id, b.id) and u.is_admin:
                    accounts.update_user(s, u.id, is_admin=False)
            ids = (a.id, b.id)
        barrier = threading.Barrier(2)
        errors: list[Exception] = []

        def run(action, target, barrier=barrier, errors=errors):
            with Session(init_db["engine"]) as s:
                barrier.wait()
                try:
                    action(s, target)
                except accounts.LastAdmin:
                    pass
                except Exception as exc:  # noqa: BLE001 - reported by the assertion below
                    errors.append(exc)

        threads = [
            threading.Thread(target=run, args=(first, ids[1])),
            threading.Thread(target=run, args=(second, ids[0])),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        assert errors == []
        with Session(init_db["engine"]) as s:
            survivors.append(
                len(
                    [u for u in accounts.list_users(s) if u.is_admin and not u.disabled]
                )
            )
            for u in accounts.list_users(s):
                if u.username_norm[0] in "ab":
                    s.delete(u)
            s.commit()
    return survivors


def test_two_admins_deleting_each_other_never_leaves_nobody(init_db, session):
    accounts.create_user(session, "owner", "password-one")
    survivors = _race(
        init_db,
        lambda s, uid: accounts.delete_user(s, uid),
        lambda s, uid: accounts.delete_user(s, uid),
    )
    assert min(survivors) >= 1


def test_delete_racing_disable_never_leaves_nobody(init_db, session):
    accounts.create_user(session, "owner", "password-one")
    survivors = _race(
        init_db,
        lambda s, uid: accounts.delete_user(s, uid),
        lambda s, uid: accounts.update_user(s, uid, disabled=True),
    )
    assert min(survivors) >= 1


def test_concurrent_creation_of_the_same_name_is_a_clean_409(init_db, session):
    import threading

    from sqlmodel import Session

    accounts.create_user(session, "owner", "password-one")
    results: list[str] = []
    barrier = threading.Barrier(4)

    def make():
        with Session(init_db["engine"]) as s:
            barrier.wait()
            try:
                accounts.create_user(s, "Racer", "password-one")
                results.append("created")
            except accounts.UsernameTaken:
                results.append("taken")
            except Exception as exc:  # noqa: BLE001 - reported by the assertion below
                results.append(repr(exc))

    threads = [threading.Thread(target=make) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(results) == ["created", "taken", "taken", "taken"]


def test_failures_slow_a_username_across_addresses_without_locking_it():
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    for i in range(FREE_ATTEMPTS):
        record_failure(limiter, f"9.9.9.{i}", "admin")
    assert retry_after(limiter, "2.2.2.2", "admin") == 0  # a burst is allowed
    record_failure(limiter, "1.1.1.1", "admin")
    # Past the burst another address must wait about a second, not for minutes.
    assert retry_after(limiter, "2.2.2.2", "admin") == 2  # 1 s window, rounded up
    now[0] += 1.1
    assert retry_after(limiter, "2.2.2.2", "admin") == 0
    # Dozens of guesses from as many addresses never build a lockout for a
    # fresh address: the escalating lockouts are per address. (Past the daily
    # ceiling a name is slower still; see the tests below.)
    for i in range(DAILY_CEILING - FREE_ATTEMPTS - 5):
        record_failure(limiter, f"10.0.{i}.1", "admin")
        now[0] += 1.1
    assert retry_after(limiter, "203.0.113.9", "admin") == 0


def _spread_failures(limiter, now, count, *, name="admin", gap=61.0):
    """``count`` failures from different addresses, a minute apart (so the per-minute slowdown never fires)."""
    for i in range(count):
        record_failure(limiter, f"10.1.{i // 250}.{i % 250}", name)
        now[0] += gap


def test_daily_ceiling_slows_a_name_for_every_address_without_locking_it():
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    _spread_failures(limiter, now, DAILY_CEILING - 1)
    assert retry_after(limiter, "203.0.113.1", "admin") == 0

    now[0] -= 61.0
    record_failure(limiter, "198.51.100.7", "admin")  # the ceiling-th failure
    wait = retry_after(limiter, "203.0.113.2", "admin")
    assert 0 < wait <= DAILY_SLOWDOWN_SEC + 1
    # Other names and addresses are unaffected.
    assert retry_after(limiter, "203.0.113.2", "someone-else") == 0
    # It is a pause, not a lockout: one attempt per slot, from anywhere.
    now[0] += DAILY_SLOWDOWN_SEC + 0.1
    assert retry_after(limiter, "203.0.113.2", "admin") == 0
    record_failure(limiter, "203.0.113.2", "admin")
    assert retry_after(limiter, "203.0.113.3", "admin") > 0
    now[0] += DAILY_SLOWDOWN_SEC + 0.1
    assert retry_after(limiter, "203.0.113.3", "admin") == 0


def test_daily_ceiling_is_not_cleared_by_a_success_and_ages_out():
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    _spread_failures(limiter, now, DAILY_CEILING)
    now[0] += DAILY_SLOWDOWN_SEC + 0.1
    record_success(limiter, "203.0.113.9", "admin")
    record_failure(limiter, "203.0.113.9", "admin")
    assert retry_after(limiter, "203.0.113.10", "admin") > 0

    # Once the failures are more than a day old the name is back to normal.
    now[0] += DAILY_WINDOW_SEC + 1
    assert retry_after(limiter, "203.0.113.10", "admin") == 0
    record_failure(limiter, "203.0.113.10", "admin")
    assert retry_after(limiter, "203.0.113.11", "admin") == 0


def test_failures_spread_over_more_than_a_day_never_reach_the_ceiling():
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    # 60 failures, but 30 minutes apart: never 50 inside one day.
    _spread_failures(limiter, now, 60, gap=1800.0)
    assert retry_after(limiter, "203.0.113.12", "admin") == 0


EVIL_CSS = "@import url(http://evil.example/x.css); body{color:red}"


def test_the_first_admin_adopts_the_old_ui_settings_with_custom_css_sanitized(
    anon_client,
):
    """The pre-accounts ui blob was saved before the sanitizer existed."""
    from app.services import app_settings

    app_settings.save(
        {
            "ui": {
                "theme": "ember",
                "customCss": EVIL_CSS,
                "themes": [{"customCss": EVIL_CSS}],
            }
        }
    )
    made = anon_client.post(
        "/api/auth/bootstrap", json={"username": "root", "password": "password-one"}
    )
    assert made.status_code == 200, made.text

    ui = anon_client.get("/api/settings").json()["ui"]
    assert ui["theme"] == "ember"
    assert ui["customCss"] == " body{color:red}"
    assert ui["themes"] == [{"customCss": " body{color:red}"}]
