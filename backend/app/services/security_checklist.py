"""The Security checklist in Settings → System: facts the server knows, as pass/warn.

It is guidance for someone about to put Horde on the internet (or who already did),
not a scanner: every line is a fact the process can see about itself and the
request that asked (was it HTTPS, is a proxy trusted, which names are allowed,
who has two-factor authentication). ``evaluate`` is a pure function of ``Facts`` so each
rule is easy to test; ``api/system.py`` gathers the facts.

``docs`` is a path under the wiki (``/wiki/<docs>``), into
``docs/ops/internet-exposure.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .auth import two_factor

Status = Literal["ok", "warn"]


#: What a proxy has to say, and what Horde needs it for.
PROXY_HEADERS = {
    "X-Forwarded-For": "to tell visitors apart",
    "X-Forwarded-Proto": "to know that a page came over HTTPS",
}


@dataclass(frozen=True)
class Facts:
    #: This request arrived over HTTPS (directly, or via a trusted proxy header).
    https: bool = False
    #: ``HORDE_TRUST_PROXY``.
    trust_proxy: bool = False
    #: Something is proxying the request: it carries ``X-Forwarded-*`` headers, or
    #: the browser's address is HTTPS while Horde was spoken to over HTTP.
    proxied: bool = False
    #: The browser's own address of the page is HTTPS (from ``Referer``).
    browser_https: bool = False
    #: The address that proxy connects from, when ``HORDE_TRUSTED_PROXIES`` leaves
    #: it out.
    unlisted_proxy: str | None = None
    #: Headers that proxy should send and does not (keys of ``PROXY_HEADERS``).
    missing_headers: tuple[str, ...] = ()
    #: Names in ``HORDE_ALLOWED_HOSTS`` that are not LAN names.
    public_hosts: tuple[str, ...] = ()
    #: ``HORDE_ALLOWED_HOSTS=*``.
    any_host: bool = False
    require_two_factor: str = two_factor.REQUIRE_OFF
    #: Usernames of enabled administrators without two-factor authentication.
    admins_without_two_factor: tuple[str, ...] = ()
    #: Usernames of enabled non-administrators without it (only read when it is
    #: required of everyone).
    members_without_two_factor: tuple[str, ...] = ()
    auth_disabled: bool = False
    allow_private_urls: bool = False
    #: ``None``: the check could not be made.
    update_available: bool | None = None


@dataclass(frozen=True)
class Item:
    id: str
    status: Status
    title: str
    detail: str
    docs: str


@dataclass(frozen=True)
class Checklist:
    #: A public name is allowed, so Horde is (or is about to be) reachable from outside.
    exposed: bool
    items: list[Item] = field(default_factory=list)


def _item(id_: str, ok: bool, title: str, good: str, bad: str, docs: str) -> Item:
    return Item(id_, "ok" if ok else "warn", title, good if ok else bad, docs)


def _names(usernames: tuple[str, ...]) -> str:
    """The first five names, then how many more."""
    text = ", ".join(usernames[:5])
    if len(usernames) > 5:
        text += f" and {len(usernames) - 5} more"
    return text


def _proxy_warning(facts: Facts) -> str:
    """What the proxy in front, or Horde's trust in it, lacks; empty when nothing."""
    said = []
    if facts.proxied and not facts.trust_proxy:
        said.append(
            "A proxy is forwarding requests but HORDE_TRUST_PROXY is off. Every "
            "visitor looks like one address (one shared sign-in throttle) and the "
            "session cookie is not marked Secure."
        )
    if facts.unlisted_proxy:
        said.append(
            "HORDE_TRUSTED_PROXIES does not list the address your proxy connects "
            f"from ({facts.unlisted_proxy}), so Horde ignores what it says."
        )
    if facts.missing_headers:
        missing = " and ".join(
            f"{h} ({PROXY_HEADERS[h]})" for h in facts.missing_headers
        )
        said.append(f"Your proxy does not send {missing}. Add that to its settings.")
    return " ".join(said)


def evaluate(facts: Facts) -> Checklist:
    exposed = bool(facts.public_hosts) or facts.any_host
    names = _names(facts.admins_without_two_factor)
    required = facts.require_two_factor == two_factor.REQUIRE_EVERYONE
    items = [
        _item(
            "https",
            facts.https,
            "Opened over HTTPS",
            "This page came over an encrypted connection.",
            "Your browser used HTTPS, but the proxy in front of Horde does not say so "
            "or is not trusted, so the session cookie is not marked Secure. See "
            "Proxy headers below."
            if facts.browser_https
            else "This page came over plain HTTP, so passwords and the session cookie "
            "cross the network unencrypted. Fine on a trusted LAN; put TLS in front "
            "before exposing Horde.",
            "ops/internet-exposure/#tls",
        ),
        _item(
            "proxy",
            not _proxy_warning(facts),
            "Proxy headers",
            "HORDE_TRUST_PROXY is set: the client address and HTTPS come from your proxy."
            if facts.trust_proxy
            else "No proxy in front of Horde was detected.",
            _proxy_warning(facts),
            "ops/internet-exposure/#proxy",
        ),
        _item(
            "hosts",
            not facts.any_host,
            "Allowed host names",
            "Only the names in HORDE_ALLOWED_HOSTS (and local names) are accepted: "
            + ", ".join(facts.public_hosts)
            if facts.public_hosts
            else "Only local names are accepted, which is right for a LAN install.",
            "HORDE_ALLOWED_HOSTS is *, which accepts any Host header and switches "
            "off the protection against DNS rebinding. List your public name instead.",
            "ops/internet-exposure/#hosts",
        ),
        _item(
            "two_factor_required",
            required,
            "Two-factor authentication required",
            "Everyone must use two-factor authentication.",
            "Two-factor authentication is optional"
            + (" for members" if facts.require_two_factor == "admins" else "")
            + ". For an internet-facing server require it of everyone in "
            "Settings → System.",
            "ops/internet-exposure/#two-step",
        ),
        _item(
            "admins_two_factor",
            not facts.admins_without_two_factor,
            "Administrators use two-factor authentication",
            "Every administrator has it on.",
            f"Without two-factor authentication: {names}.",
            "ops/internet-exposure/#two-step",
        ),
        *(
            [
                _item(
                    "members_two_factor",
                    not facts.members_without_two_factor,
                    "Every account has enrolled",
                    "Every account has two-factor authentication on.",
                    "Not enrolled yet: "
                    f"{_names(facts.members_without_two_factor)}. Until an account "
                    "enrolls, anyone who learns its password can set up their own "
                    "authenticator on it first. Have every account enroll before "
                    "you open the port.",
                    "ops/internet-exposure/#two-step",
                )
            ]
            if required
            else []
        ),
        _item(
            "auth_enabled",
            not facts.auth_disabled,
            "Sign-in is on",
            "Horde asks everyone to sign in.",
            "HORDE_AUTH_DISABLED is set: anyone who can reach the port acts as an "
            "administrator unless your proxy authenticates them. Never on the internet "
            "without one.",
            "ops/internet-exposure/#no-auth",
        ),
        _item(
            "private_urls",
            not facts.allow_private_urls,
            "Downloads cannot reach private addresses",
            "Links that point at your LAN are refused.",
            "HORDE_ALLOW_PRIVATE_URLS is set: a signed-in user can make the server "
            "fetch addresses on your network.",
            "ops/internet-exposure/#private-urls",
        ),
        _item(
            "updates",
            facts.update_available is False,
            "Updates",
            "This is the newest release.",
            "A newer release is available. Keep an internet-facing server updated."
            if facts.update_available
            else "Horde could not check for updates just now.",
            "ops/internet-exposure/#updates",
        ),
    ]
    return Checklist(exposed=exposed, items=items)
