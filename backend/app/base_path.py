"""Horde under a path of a shared address (``HORDE_BASE_PATH=/horde``).

A reverse proxy that gives every app a path of one host name sends Horde
``/horde/...``. Everything inside Horde goes on using paths from the root:
``BasePathMiddleware`` takes the prefix off each request before anything looks
at its path, and what leaves for the browser gets it back: the page, the web app
manifest, redirects, cookies and the media links in a stream's manifest. The
page tells the frontend the prefix (``frontend/src/basePath.ts``), which puts it
on every address it uses.

A proxy may also take the prefix off itself: a request without it is answered the
same, which keeps health checks at ``/api/ping`` working too. (A browser that is
signed in sends its cookie under the prefix only.)
"""

from __future__ import annotations

import json
import logging
import os
import re
from html import escape
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request, cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config

logger = logging.getLogger(__name__)

#: The page's paths of its own files. Links to other sites have a scheme.
_OWN_FILE = re.compile(r'\b(href|src)="/(?!/)')


def _refused() -> str:
    """The value of ``HORDE_BASE_PATH`` when it is no path Horde can use."""
    given = os.environ.get("HORDE_BASE_PATH", "").strip()
    return given if given.strip("/") and not config.BASE_PATH else ""


def report() -> None:
    """Say in the log which path is in use, or that the setting was no path."""
    given = _refused()
    if config.BASE_PATH:
        logger.info("Serving Horde at the path %s (HORDE_BASE_PATH)", config.BASE_PATH)
    elif given:
        logger.warning(
            "Ignoring HORDE_BASE_PATH %r: it must be a path such as /horde, of "
            "letters, digits, dots, dashes and underscores, and not begin with a "
            "path Horde uses itself (such as /api or /watch)",
            given,
        )


def public_path(path: str) -> str:
    """A path of this Horde as the browser has to ask for it."""
    return config.BASE_PATH + path


def cookie_path() -> str:
    """Where cookies apply: not for the other apps at the same address."""
    return config.BASE_PATH or "/"


def _unless_started(html: str, text: str) -> str:
    """The page with a hint that shows only while the app has not: where the
    proxy and Horde do not agree on the path, its scripts are not found, and
    without this the page stays white."""
    # Part of it can be the address asked for: no quote, tag or escape gets through.
    # (Nothing is left to escape then; it says so to the code scanner.)
    css = escape("".join(c if c.isalnum() or c in " .,:/_-()" else " " for c in text))
    return html.replace(
        "</head>",
        "  <style>@keyframes horde-hint{to{visibility:visible}}"
        f'#root:empty::after{{content:"{css}";position:fixed;inset:0;'
        "padding:4rem max(1rem,50vw - 16rem);font:16px/1.5 system-ui,sans-serif;"
        "color:#d1d5db;background:#08090c;visibility:hidden;"
        "animation:horde-hint 0s 8s forwards}</style>\n  </head>",
        1,
    )


def page(html: str) -> str:
    """``index.html`` for the base path, which it also names for the frontend."""
    base = config.BASE_PATH
    html = _OWN_FILE.sub(rf'\1="{base}/', html)
    html = html.replace(
        "<head>", f'<head>\n    <meta name="horde-base-path" content="{base}" />', 1
    )
    return _unless_started(
        html,
        f"Horde is still loading. If nothing else shows up: it is set to {base} "
        "(HORDE_BASE_PATH), and the reverse proxy has to serve it at that same path.",
    )


def strange_page(html: str, path: str) -> str:
    """``index.html`` for an address that is none of the app's, at the root. It may
    be the path a proxy serves Horde at, with nobody having told Horde."""
    if given := _refused():
        return _unless_started(
            html,
            f"Horde cannot use the path in HORDE_BASE_PATH, {given[:40]}. It has to be "
            "one such as /horde, of letters, digits, dots, dashes and underscores, and "
            "not one of its own such as /api or /watch. Change it, in the reverse "
            "proxy too, and restart Horde.",
        )
    first = path.strip("/").split("/")[0]
    if not first or first.lower() in config.RESERVED_BASE_PATHS:
        return html
    return _unless_started(
        html,
        f"Horde was opened at /{first[:40]} and cannot find its files there. If a "
        f"reverse proxy serves it at that path, set HORDE_BASE_PATH to /{first[:40]} "
        "and restart Horde.",
    )


def web_manifest(text: str) -> str:
    """``manifest.json`` for the base path: the installed app opens and covers it."""
    data: dict[str, Any] = json.loads(text)
    for key in ("id", "start_url", "scope"):
        data[key] = public_path(data[key])
    for icon in data["icons"]:
        icon["src"] = public_path(icon["src"])
    data["share_target"]["action"] = public_path(data["share_target"]["action"])
    return json.dumps(data)


def worker(script: str) -> str:
    """The service worker with the base path in it (``frontend/src/offline/sw.ts``)."""
    return script.replace("__HORDE_BASE_PATH__", config.BASE_PATH)


def first_cookie(request: Request, name: str) -> str | None:
    """The cookie ``name``. Under a base path, the one for the longest path, which
    browsers send first: one left from another path of this address comes after it."""
    if not config.BASE_PATH:
        return request.cookies.get(name)
    for line in request.headers.getlist("cookie"):
        for pair in line.split(";"):
            value = cookie_parser(pair).get(name)
            if value is not None:
                return value
    return None


class BasePathMiddleware:
    """Takes ``HORDE_BASE_PATH`` off requests and puts it on redirects."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        base = config.BASE_PATH
        if not base or scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        scope = dict(scope)
        path: str = scope["path"]
        if path == base or path.startswith(base + "/"):
            scope["path"] = path = path[len(base) :] or "/"
            raw: bytes = scope.get("raw_path") or b""
            if raw.startswith(base.encode()):
                scope["raw_path"] = raw[len(base) :] or b"/"
        elif path.startswith("//"):
            # nginx takes the path off this way with "location /horde" and a slash
            # after the port.
            scope["path"] = path = "/" + path.lstrip("/")
            scope["raw_path"] = b"/" + (scope.get("raw_path") or b"").lstrip(b"/")
        if path == "/openapi.json":
            scope["root_path"] = base  # FastAPI names it as the API's address
        host = Headers(scope=scope).get("host", "")

        async def send_with_base(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                location = headers.get("location")
                if location:
                    headers["location"] = _based(location, host)
            await send(message)

        await self.app(scope, receive, send_with_base)


def _based(location: str, host: str) -> str:
    """A redirect of our own (Starlette's for a missing slash), under the base
    path. Without scheme and host: the proxy may serve another of both."""
    parts = urlsplit(location)
    if parts.netloc not in ("", host) or not parts.path.startswith("/"):
        return location
    return public_path(parts._replace(scheme="", netloc="").geturl())
