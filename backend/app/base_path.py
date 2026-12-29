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
import re
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request, cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import config

#: The page's paths of its own files. Links to other sites have a scheme.
_OWN_FILE = re.compile(r'\b(href|src)="/(?!/)')
#: FastAPI's pages, which find the schema through ``root_path``.
_DOCS = frozenset({"/docs", "/redoc", "/openapi.json"})


def public_path(path: str) -> str:
    """A path of this Horde as the browser has to ask for it."""
    return config.BASE_PATH + path


def cookie_path() -> str:
    """Where cookies apply: not for the other apps at the same address."""
    return config.BASE_PATH or "/"


def page(html: str) -> str:
    """``index.html`` for the base path, which it also names for the frontend."""
    base = config.BASE_PATH
    html = _OWN_FILE.sub(rf'\1="{base}/', html)
    return html.replace(
        "<head>", f'<head>\n    <meta name="horde-base-path" content="{base}" />', 1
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
    """The cookie ``name`` for the longest path, which browsers send first. One
    left from another path of this address comes after it."""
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
        if path in _DOCS:
            scope["root_path"] = base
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
