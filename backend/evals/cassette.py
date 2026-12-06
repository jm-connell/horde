"""Recorded model answers, replayed so the evals run without a provider.

A cassette holds, for one model, the vector of every text that was embedded
and the reply to every chat request. It answers in place of the provider's
HTTP client, so Horde's own request building and response parsing run
unchanged. Given a live endpoint it forwards what it has not seen and records
the answer; without one, an unseen request is a miss and the run is stale.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import numpy as np

from app.services.ai import provider

#: Recordings the CI gate replays (committed).
CASSETTES = Path(__file__).parent / "cassettes"
#: Recordings of models that were only compared (not committed).
CACHE = Path(__file__).parent / ".cache"

_RETRY_STATUS = (429, 502, 503)
_RETRY_WAITS_SEC = (2.0, 8.0)
_PREFETCH_BATCH = 32


class StaleRecording(Exception):
    """The run sent the model something its recording does not hold."""

    def __init__(self, model: str, misses: list[str]):
        super().__init__(
            f"{len(misses)} request(s) to {model} are not in its recording: what "
            f"Horde sends the model has changed (first: {misses[0][:80]!r}). "
            "Re-record with `python -m evals record` "
            "(docs/development/ai-evals.md)."
        )


def slug(model: str) -> str:
    """``model`` as a file name."""
    return re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-")


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _slim_reply(status: int, body: Any) -> dict[str, Any]:
    """The parts of a chat response Horde reads, without ids, usage or account data."""
    if not isinstance(body, dict):
        return {"status": status, "body": {}}
    if status >= 400:
        error = body.get("error")
        kept = (
            {k: error[k] for k in ("message", "code") if k in error}
            if isinstance(error, dict)
            else {}
        )
        return {"status": status, "body": {"error": kept}}
    choices = body.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else {}
    message = choice.get("message") if isinstance(choice, dict) else None
    if not isinstance(message, dict):
        return {"status": status, "body": {"choices": []}}
    kept = {
        k: message[k]
        for k in ("content", "reasoning", "reasoning_content", "thinking")
        if isinstance(message.get(k), str)
    }
    slim = {"message": kept, "finish_reason": choice.get("finish_reason")}
    return {"status": status, "body": {"choices": [slim]}}


class Cassette:
    """One model's recorded vectors and chat replies."""

    def __init__(
        self, directory: Path, model: str, *, live: httpx.Client | None = None
    ):
        self.model = model
        self._live = live
        self._embed_path = directory / f"{slug(model)}.embed.npy"
        self._chat_path = directory / f"{slug(model)}.chat.json"
        self._vectors: dict[str, np.ndarray] = {}
        if self._embed_path.exists():
            rows = np.load(self._embed_path)
            self._vectors = {
                key.decode(): vector
                for key, vector in zip(rows["key"], rows["vector"], strict=True)
            }
        self._replies: dict[str, dict[str, Any]] = (
            json.loads(self._chat_path.read_text(encoding="utf-8"))
            if self._chat_path.exists()
            else {}
        )
        self._used: set[str] = set()
        self._misses: list[str] = []
        self._failures: list[str] = []
        #: What the live calls of this run cost, when the provider reports it.
        self.cost_usd = 0.0
        self.tokens = 0

    def has_recording(self) -> bool:
        return bool(self._vectors or self._replies)

    # -- answering -----------------------------------------------------------

    def _post(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        if self._live is None:
            raise RuntimeError("cassette has no live endpoint")
        for wait in _RETRY_WAITS_SEC:
            resp = self._live.post(path, json=payload)
            if resp.status_code not in _RETRY_STATUS:
                return resp
            time.sleep(wait)
        return self._live.post(path, json=payload)

    def _count_usage(self, body: Any) -> None:
        usage = body.get("usage") if isinstance(body, dict) else None
        if isinstance(usage, dict):
            self.tokens += int(usage.get("total_tokens") or 0)
            self.cost_usd += float(usage.get("cost") or 0.0)

    def _fetch(self, texts: list[str], payload: dict[str, Any]) -> httpx.Response:
        """Ask the live endpoint for the vectors of ``texts`` and keep them."""
        resp = self._post("/embeddings", {**payload, "input": texts})
        body = resp.json() if resp.is_success else None
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list) or len(rows) != len(texts):
            return httpx.Response(max(resp.status_code, 400), content=resp.content)
        rows.sort(key=lambda row: int(row.get("index", 0)))
        for text, row in zip(texts, rows, strict=True):
            # Stored (and answered) as float16: a live run then scores exactly
            # what its replay will.
            self._vectors[_key(text)] = np.asarray(row["embedding"], np.float16)
        self._count_usage(body)
        return resp

    def prefetch(self, texts: Iterable[str]) -> None:
        """With a live endpoint, fetch the vectors of ``texts`` in a few large
        requests, so the run that follows need not ask for them one at a time.

        Only a shortcut: a text the run then sends differently is fetched when
        it is asked for, and one it never sends is not saved.
        """
        if self._live is None:
            return
        missing = list(
            dict.fromkeys(
                t for t in texts if t.strip() and _key(t) not in self._vectors
            )
        )
        for start in range(0, len(missing), _PREFETCH_BATCH):
            batch = missing[start : start + _PREFETCH_BATCH]
            if not self._fetch(batch, {"model": self.model}).is_success:
                return

    def _embeddings(self, payload: dict[str, Any]) -> httpx.Response:
        raw = payload["input"]
        texts: list[str] = raw if isinstance(raw, list) else [raw]
        missing = list(dict.fromkeys(t for t in texts if _key(t) not in self._vectors))
        if missing and self._live is None:
            self._misses += missing
            return httpx.Response(503, json={"error": {"message": "not recorded"}})
        if missing:
            resp = self._fetch(missing, payload)
            if not resp.is_success:
                self._failures.append(f"HTTP {resp.status_code}: {resp.text[:300]}")
                return resp
        keys = [_key(t) for t in texts]
        self._used.update(keys)
        data = [
            {"index": i, "embedding": self._vectors[k].astype(np.float64).tolist()}
            for i, k in enumerate(keys)
        ]
        return httpx.Response(200, json={"data": data})

    def _chat(self, payload: dict[str, Any]) -> httpx.Response:
        key = _key(json.dumps(payload, sort_keys=True))
        reply = self._replies.get(key)
        if reply is None and self._live is None:
            self._misses.append(str(payload["messages"][-1].get("content", "")))
            return httpx.Response(503, json={"error": {"message": "not recorded"}})
        if reply is None:
            resp = self._post("/chat/completions", payload)
            try:
                body = resp.json()
            except ValueError:
                body = None
            self._count_usage(body)
            reply = self._replies[key] = _slim_reply(resp.status_code, body)
        self._used.add(key)
        return httpx.Response(reply["status"], json=reply["body"])

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            # Reachable (``/models``), and never an Ollama server (``/api/version``):
            # downloading models is not the evals' business.
            ok = path.endswith("/models")
            return httpx.Response(200 if ok else 404, json={"data": []})
        payload = json.loads(request.content)
        if path.endswith("/embeddings"):
            return self._embeddings(payload)
        if path.endswith("/chat/completions"):
            return self._chat(payload)
        return httpx.Response(404, json={})

    @contextmanager
    def serving(self) -> Iterator[None]:
        """Answer every AI provider request from this cassette inside the block.

        Patches the HTTP client the provider builds (the seam the test suite's
        ``serve_ai`` fixture uses). The provider swallows some failures (a query
        that cannot be embedded falls back to keyword search), which would
        pass as a lower score, so leaving the block with a request the
        recording lacks raises ``StaleRecording`` and one the live provider
        refused raises ``RuntimeError``.
        """
        transport = httpx.MockTransport(self._handle)

        def client(api: Any, timeout: Any = None) -> httpx.Client:
            return httpx.Client(base_url=api.base_url, transport=transport)

        provider.invalidate_resolved_url()
        try:
            with (
                patch.object(provider.OpenAICompatProvider, "_client", client),
                patch.object(provider.OllamaAdmin, "_client", client),
            ):
                yield
        except Exception as exc:
            # Whatever the app made of it, the cause is the one worth reading.
            problem = self._problem()
            if problem is None:
                raise
            raise problem from exc
        finally:
            provider.invalidate_resolved_url()
        problem = self._problem()
        if problem is not None:
            raise problem

    def _problem(self) -> Exception | None:
        if self._misses:
            return StaleRecording(self.model, self._misses)
        if self._failures:
            return RuntimeError(f"{self.model}: provider failed: {self._failures[0]}")
        return None

    # -- storing -------------------------------------------------------------

    def save(self) -> None:
        """Write what the run used; answers it no longer asked for are dropped."""
        vectors = {k: v for k, v in self._vectors.items() if k in self._used}
        replies = {k: v for k, v in self._replies.items() if k in self._used}
        self._embed_path.parent.mkdir(parents=True, exist_ok=True)
        if vectors:
            dim = len(next(iter(vectors.values())))
            rows = np.zeros(
                len(vectors), dtype=[("key", "S64"), ("vector", np.float16, (dim,))]
            )
            for row, key in zip(rows, sorted(vectors), strict=True):
                row["key"] = key.encode()
                row["vector"] = vectors[key]
            np.save(self._embed_path, rows)
        else:
            self._embed_path.unlink(missing_ok=True)
        if replies:
            ordered = dict(sorted(replies.items()))
            text = json.dumps(ordered, indent=1, ensure_ascii=False)
            self._chat_path.write_text(text + "\n", encoding="utf-8", newline="\n")
        else:
            self._chat_path.unlink(missing_ok=True)
