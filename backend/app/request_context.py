"""Request correlation: one ``request_id`` per HTTP request, echoed to the client.

The same middleware counts responses by status class for ``GET /api/metrics`` and
logs one ``app.http`` DEBUG line per request with its timings (kept by the server
log file, ``services/server_log``).
"""

from __future__ import annotations

import logging
import time
import uuid
from urllib.parse import quote

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .logging_config import request_id_var, sane_request_id

REQUEST_ID_HEADER = "X-Request-ID"
#: The server log page's own reads, every few seconds, would bury everything else.
SERVER_LOG_PATH = "/api/system/logs"
#: Longer paths are cut: anyone, signed in or not, chooses what they say.
_MAX_PATH = 300

http_logger = logging.getLogger("app.http")


def _logged_path(path: str) -> str:
    """The path as sent (percent-escaped again), so a decoded newline cannot start
    a forged line in the log; cut at ``_MAX_PATH``."""
    escaped = quote(path, safe="/:@!$&'()*+,;=-._~")
    return escaped if len(escaped) <= _MAX_PATH else f"{escaped[:_MAX_PATH]}…"


def _size(sent: int) -> str:
    if sent < 1024:
        return f"{sent} B"
    if sent < 1024 * 1024:
        return f"{sent / 1024:.1f} KB"
    return f"{sent / (1024 * 1024):.1f} MB"


class RequestIdMiddleware:
    """Sets the ``request_id`` log context and the ``X-Request-ID`` response header.

    The client's own ``X-Request-ID`` is reused when it is short and printable (so a
    reverse proxy's ID follows the request into Horde's logs); otherwise a new one is
    generated.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = None
        for key, value in scope["headers"]:
            if key == b"x-request-id":
                incoming = sane_request_id(value.decode("latin-1"))
                break
        request_id = incoming or uuid.uuid4().hex[:16]
        token = request_id_var.set(request_id)
        # For handlers that run after this middleware has unwound (the 500 handler).
        scope.setdefault("state", {})["request_id"] = request_id
        stats = (
            getattr(scope["app"].state, "request_stats", None)
            if "app" in scope
            else None
        )
        started = time.monotonic()
        status = 500  # what the client sees if the app raises before responding
        first_byte: float | None = None
        sent = 0

        async def send_with_id(message: Message) -> None:
            nonlocal status, first_byte, sent
            if message["type"] == "http.response.start":
                status = message["status"]
                first_byte = time.monotonic()
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            elif message["type"] == "http.response.body":
                sent += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.monotonic() - started
            path = scope.get("path", "")
            if not path.startswith(SERVER_LOG_PATH):
                # The path only: a query string can carry a signed media token.
                http_logger.debug(
                    "%s %s %d, %s in %.0f ms (first byte %s)",
                    scope.get("method"),
                    _logged_path(path),
                    status,
                    _size(sent),
                    elapsed * 1000,
                    "none"
                    if first_byte is None
                    else f"{(first_byte - started) * 1000:.0f} ms",
                )
            request_id_var.reset(token)
            if stats is not None:
                stats.record(status, elapsed)
