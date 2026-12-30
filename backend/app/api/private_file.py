"""Files that not every account on a device may see."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, Response

#: Without it a browser shows its copy for days without asking, to whoever signs in
#: next too. With it, it keeps the copy but asks each time.
ASK_EACH_TIME = {"Cache-Control": "private, no-cache"}


def private_file(request: Request, path: Path, media_type: str) -> Response:
    """The file, or 304 when the browser's copy is still the same."""
    file = FileResponse(
        path, media_type=media_type, headers=ASK_EACH_TIME, stat_result=path.stat()
    )
    etag = file.headers["etag"]
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={**ASK_EACH_TIME, "ETag": etag})
    return file
