"""The monitoring token: a read-only credential for dashboards and Prometheus.

It is not an account. A request that carries it as ``Authorization: Bearer
<token>`` may read the routes in ``auth.MONITORING_ROUTES`` (aggregate stats,
the health snapshot, the metrics) and nothing else; anywhere else the header
is ignored, as if no credentials were sent. There is at most one token. Only
its SHA-256 is stored (the token is 256 random bits, so a slow hash adds
nothing), and the token itself is shown once, when it is made.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import delete, update
from sqlmodel import Session, col, select

from ...models import MonitoringToken, as_utc, utcnow
from .accounts import AccountError

PREFIX = "hrd_mon_"
#: Characters of the token (after the prefix) kept to recognise it in Settings.
HINT_CHARS = 4
#: ``last_used_at`` is written at most this often (dashboards poll every few seconds).
TOUCH_EVERY = timedelta(minutes=1)


class MonitoringTokenExists(AccountError):
    status_code = 409
    code = "monitoring_token_exists"


class MonitoringTokenMissing(AccountError):
    status_code = 404
    code = "monitoring_token_missing"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def bearer_token(authorization: str | None) -> str | None:
    """The monitoring token in an ``Authorization: Bearer <token>`` header, else ``None``.

    A bearer value without the ``hrd_mon_`` prefix belongs to something else (an
    auth proxy passing its own token on) and counts as no credentials.
    """
    scheme, _, value = (authorization or "").strip().partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not value.startswith(PREFIX):
        return None
    return value


def current(session: Session) -> MonitoringToken | None:
    return session.exec(select(MonitoringToken)).first()


def _issue(session: Session) -> tuple[MonitoringToken, str]:
    token = PREFIX + secrets.token_urlsafe(32)
    row = MonitoringToken(
        token_hash=hash_token(token), hint=token[: len(PREFIX) + HINT_CHARS]
    )
    session.execute(delete(MonitoringToken))
    session.add(row)
    session.commit()
    session.refresh(row)
    return row, token


def create(session: Session) -> tuple[MonitoringToken, str]:
    """A new token (the row and the token, which is never readable again)."""
    if current(session) is not None:
        raise MonitoringTokenExists(
            "A monitoring token already exists. Rotate it to get a new one."
        )
    return _issue(session)


def rotate(session: Session) -> tuple[MonitoringToken, str]:
    """Replace the token: the old one stops working at once."""
    if current(session) is None:
        raise MonitoringTokenMissing("There is no monitoring token to rotate.")
    return _issue(session)


def revoke(session: Session) -> None:
    session.execute(delete(MonitoringToken))
    session.commit()


def verify(session: Session, presented: str) -> bool:
    """Whether ``presented`` is the token (constant time); notes when it was used."""
    row = current(session)
    if row is None or not hmac.compare_digest(hash_token(presented), row.token_hash):
        return False
    now = utcnow()
    last = as_utc(row.last_used_at)
    if last is None or now - last >= TOUCH_EVERY:
        # Keyed on the hash: a rotation that lands meanwhile is not stamped as used.
        session.execute(
            update(MonitoringToken)
            .where(col(MonitoringToken.token_hash) == row.token_hash)
            .values(last_used_at=now)
        )
        session.commit()
    return True
