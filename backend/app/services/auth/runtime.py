"""Per-app authentication state: configuration, throttle, signing key.

One ``AuthRuntime`` is built by ``install_security`` and kept on
``app.state.auth``. Nothing here is module-level state, so each test app (and the
CLI) gets its own limiter and key cache.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import threading
from dataclasses import dataclass, field

from fastapi import Request

from ...context import get_paths
from . import media_token, passwords
from .alerts import FailureWatch
from .hash_gate import HashGate
from .limiter import LoginLimiter
from .login_tickets import PendingLogins
from .reset_codes import ResetCodes

logger = logging.getLogger(__name__)

AUTH_DISABLED_ENV = "HORDE_AUTH_DISABLED"
TRUST_PROXY_ENV = "HORDE_TRUST_PROXY"
TRUSTED_USER_HEADER_ENV = "HORDE_TRUSTED_USER_HEADER"
PROXY_HOPS_ENV = "HORDE_TRUSTED_PROXY_HOPS"
TRUSTED_PROXIES_ENV = "HORDE_TRUSTED_PROXIES"

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class ConfigError(RuntimeError):
    """An unsafe or inconsistent authentication setting; Horde refuses to start."""


def _truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def parse_trusted_proxies(raw: str) -> tuple[Network, ...]:
    """Comma- or space-separated addresses and CIDR ranges, IPv4 or IPv6."""
    networks: list[Network] = []
    for entry in re.split(r"[\s,]+", raw.strip()):
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError as exc:
            raise ConfigError(
                f"{TRUSTED_PROXIES_ENV}: {entry!r} is not an IP address or CIDR "
                "range. List your reverse proxy's address, for example "
                f"{TRUSTED_PROXIES_ENV}=172.18.0.0/16 or 10.0.0.2."
            ) from exc
    return tuple(networks)


def _peer_ip(
    host: str | None,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return None  # "unknown", a Unix socket, the test client's name
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped  # a dual-stack socket reports ::ffff:10.0.0.2
    return ip


def _without_port(entry: str) -> str:
    """``ip:port`` and ``[v6]:port`` as the bare address (a bare IPv6 address is left alone)."""
    if entry.startswith("["):
        return entry[1:].partition("]")[0]
    if entry.count(":") == 1:
        return entry.partition(":")[0]
    return entry


@dataclass(frozen=True)
class AuthConfig:
    """Operator switches from the environment.

    ``disabled`` is for deployments behind a reverse proxy that already
    authenticates users: Horde stops asking for a login and runs as one
    administrator, or as the account named by ``trusted_user_header`` (honoured
    only with ``trust_proxy``).
    """

    disabled: bool = False
    trust_proxy: bool = False
    trusted_user_header: str = ""
    #: Proxies in front of Horde that append to ``X-Forwarded-For``; the client
    #: address is the entry that many places from the right (the left is whatever
    #: the client claimed).
    proxy_hops: int = 1
    #: The proxies whose forwarded headers (and user header) count. Empty: any
    #: peer, which is how Horde behaved before the setting existed.
    trusted_proxies: tuple[Network, ...] = ()

    def trusts_peer(self, host: str | None) -> bool:
        """Whether the direct TCP peer ``host`` may speak for the client."""
        if not self.trust_proxy:
            return False
        if not self.trusted_proxies:
            return True
        ip = _peer_ip(host)
        return ip is not None and any(ip in net for net in self.trusted_proxies)

    def __post_init__(self) -> None:
        if self.disabled and self.trusted_user_header and not self.trust_proxy:
            # Without trust the header is ignored and everyone would be the admin.
            raise ConfigError(
                f"{TRUSTED_USER_HEADER_ENV} is set but {TRUST_PROXY_ENV} is not. "
                "Horde would ignore the header and treat every request as the "
                f"administrator. Set {TRUST_PROXY_ENV}=1 (only behind a proxy that "
                f"sets that header) or unset {TRUSTED_USER_HEADER_ENV}."
            )
        if self.proxy_hops < 1:
            raise ConfigError(f"{PROXY_HOPS_ENV} must be 1 or more")

    @classmethod
    def from_env(cls) -> AuthConfig:
        try:
            hops = int(os.environ.get(PROXY_HOPS_ENV, "1") or "1")
        except ValueError as exc:
            raise ConfigError(f"{PROXY_HOPS_ENV} must be a whole number") from exc
        config = cls(
            disabled=_truthy(os.environ.get(AUTH_DISABLED_ENV)),
            trust_proxy=_truthy(os.environ.get(TRUST_PROXY_ENV)),
            trusted_user_header=os.environ.get(TRUSTED_USER_HEADER_ENV, "")
            .strip()
            .lower(),
            proxy_hops=hops,
            trusted_proxies=parse_trusted_proxies(
                os.environ.get(TRUSTED_PROXIES_ENV, "")
            ),
        )
        config.log_proxy_trust()
        return config

    def log_proxy_trust(self) -> None:
        """Say at start-up which peers may speak for the client.

        The messages spell the setting names out and leave their values to the
        operator's own configuration: code scanning treats anything named
        "trusted" as a secret and reports logging it.
        """
        if not self.trust_proxy:
            if self.trusted_proxies:
                logger.warning(
                    "HORDE_TRUSTED_PROXIES is set but HORDE_TRUST_PROXY is not: "
                    "forwarded headers are ignored from every client."
                )
            return
        header_auth = self.disabled and bool(self.trusted_user_header)
        honoured = "X-Forwarded-For and X-Forwarded-Proto" + (
            " and the HORDE_TRUSTED_USER_HEADER header" if header_auth else ""
        )
        source = (
            "the addresses in HORDE_TRUSTED_PROXIES"
            if self.trusted_proxies
            else "any client (HORDE_TRUSTED_PROXIES is not set)"
        )
        logger.info(
            "HORDE_TRUST_PROXY is set: %s are honoured from %s; the client address "
            "is the entry %s from the right of X-Forwarded-For "
            "(HORDE_TRUSTED_PROXY_HOPS).",
            honoured,
            source,
            self.proxy_hops,
        )
        if header_auth and not self.trusted_proxies:
            logger.warning(
                "The HORDE_TRUSTED_USER_HEADER header is accepted from any client "
                "that can reach this port: anyone who reaches Horde without going "
                "through the proxy can act as any user, including the "
                "administrator. Set HORDE_TRUSTED_PROXIES to the proxy's address "
                "to accept it only from there."
            )


@dataclass
class AuthRuntime:
    config: AuthConfig = field(default_factory=AuthConfig)
    limiter: LoginLimiter = field(default_factory=LoginLimiter)
    #: Throttles wrong monitoring tokens, per client address (``auth.py``). Its own
    #: instance, so a dashboard's requests never use up the sign-in budget.
    monitor_limiter: LoginLimiter = field(default_factory=LoginLimiter)
    #: Caps password hashes running at once (503 ``busy`` beyond it).
    hashing: HashGate = field(default_factory=HashGate)
    #: "Forgot password?" codes written to the server log.
    reset_codes: ResetCodes = field(default_factory=ResetCodes)
    #: Counts failed sign-ins per name to tell the administrator about an attack.
    failure_watch: FailureWatch = field(default_factory=FailureWatch)
    #: The last ``require_two_factor`` value read, kept if the settings file goes
    #: unreadable (see ``auth.two_factor_requirement``).
    two_factor_requirement: str = "off"
    #: Tickets between the password step and the code step of a two-factor sign-in.
    pending_logins: PendingLogins = field(default_factory=PendingLogins)
    #: How often an open event stream re-checks that its caller may still be
    #: there (also its keepalive cadence). Tests shorten it.
    stream_recheck_seconds: float = 15.0
    #: Serialises "is the user table empty?" with the insert that fills it.
    bootstrap_lock: threading.Lock = field(default_factory=threading.Lock)
    _secret: bytes | None = field(default=None, repr=False)
    _dummy_hash: str | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def secret(self) -> bytes:
        """The media-URL signing key (``DATA_DIR/secret_key``, created on first use)."""
        with self._lock:
            if self._secret is None:
                self._secret = media_token.load_or_create_secret(
                    get_paths().data / "secret_key"
                )
            return self._secret

    def dummy_hash(self) -> str:
        """A valid hash nobody knows the password of, for unknown-user timing."""
        with self._lock:
            if self._dummy_hash is None:
                self._dummy_hash = passwords.hash_password(os.urandom(16).hex())
            return self._dummy_hash

    # --- Request helpers --------------------------------------------------

    def trusts_forwarding(self, request: Request) -> bool:
        """Whether this request came straight from a proxy whose headers count."""
        return self.config.trusts_peer(request.client.host if request.client else None)

    def client_address(self, request: Request) -> str:
        """The caller's IP; X-Forwarded-For only from a trusted proxy."""
        if self.trusts_forwarding(request):
            # Hops count only once the peer is known to be the (last) proxy.
            # Our own proxy appends the address it saw; everything left of that is
            # client-controlled and must not decide who gets rate limited. A proxy
            # that adds its own header line (HAProxy ``option forwardfor``) leaves
            # the client's line first, so every line counts, joined in order.
            chain = [
                _without_port(part.strip())
                for line in request.headers.getlist("x-forwarded-for")
                for part in line.split(",")
                if part.strip()
            ]
            if len(chain) >= self.config.proxy_hops:
                return chain[-self.config.proxy_hops]
        return request.client.host if request.client else "unknown"

    def is_https(self, request: Request) -> bool:
        if self.trusts_forwarding(request):
            proto = request.headers.get("x-forwarded-proto", "")
            if proto:
                return proto.split(",")[0].strip().lower() == "https"
        return request.url.scheme == "https"
