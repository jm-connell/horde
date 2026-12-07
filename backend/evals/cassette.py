"""Recorded model answers, replayed so the evals run without a provider.

A cassette holds, for one model, the vector of every text that was embedded
and the reply to every chat request (streamed or not), each keyed by the whole
request that asked for it. A deck is the cassettes of one run, one per model
it talks to: Ask alone uses a chat model, an embedding model and a judge. Both
answer in place of the provider's HTTP client, so Horde's own request building
and response parsing run unchanged. Given a live endpoint they forward what
they have not seen and record the answer; without one, an unseen request is a
miss and the run is stale.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import patch

import httpx
import numpy as np

from app.services.ai import provider

#: Recordings the CI gate replays (committed), in a folder per task.
CASSETTES = Path(__file__).parent / "cassettes"
#: Recordings of models that were only compared (not committed).
CACHE = Path(__file__).parent / ".cache"

_RETRY_STATUS = (429, 502, 503)
_RETRY_WAITS_SEC = (2.0, 8.0)
_BATCH_TEXTS = 32
#: A refusal of this one request (a format the model lacks, thinking it will
#: not turn off): the model's answer, recorded so a replay takes the same
#: path. Any other failure is the endpoint's (a key, a limit, an outage): it
#: fails the run and is asked again next time.
_REFUSAL_STATUS = (400, 422)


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


@contextmanager
def _replacing(path: Path) -> Iterator[BinaryIO]:
    """A file to write ``path``'s new content to, put in its place whole when
    the block ends: a comparison running at the same time never reads it
    half written."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        with part.open("wb") as out:
            yield out
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def recorded(kind: str, model: str) -> Path:
    """Where the committed recording of ``model``'s run of the eval ``kind``
    is kept. A folder of its own: the run's other models (the embedding
    model, the judge) are asked about this model's answers, and a committed
    recording holds only what its run asked for, so two tested models
    cannot share one file of theirs."""
    return CASSETTES / kind / slug(model)


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _vector_key(params: dict[str, Any], text: str) -> str:
    """A vector's key: its text and everything else in the request (the model,
    the encoding…), so a change to either is a request the recording lacks."""
    return _key(json.dumps(params, sort_keys=True) + "\n" + text)


_USAGE = ("prompt_tokens", "completion_tokens", "total_tokens", "cost")


def _slim_usage(body: Any) -> dict[str, float]:
    """What a reply cost: token counts and, where the provider says, dollars."""
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return {}
    return {k: usage[k] for k in _USAGE if isinstance(usage.get(k), (int, float))}


def _slim_reply(status: int, body: Any) -> dict[str, Any]:
    """The parts of a chat response Horde reads, without ids or account data."""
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


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _as_stream(reply: dict[str, Any]) -> httpx.Response:
    """A recorded reply as the event stream a streamed request gets: the whole
    text in one piece, then the usage."""
    choices = reply["body"].get("choices") or [{}]
    text = (choices[0].get("message") or {}).get("content") or ""
    last = {"delta": {}, "finish_reason": choices[0].get("finish_reason")}
    chunks: list[dict[str, Any]] = [
        {"choices": [{"delta": {"content": text}}]},
        {"choices": [last], "usage": reply.get("usage") or {}},
    ]
    lines = [f"data: {json.dumps(chunk)}" for chunk in chunks] + ["data: [DONE]"]
    return httpx.Response(
        200,
        content=("\n\n".join(lines) + "\n\n").encode(),
        headers={"content-type": "text/event-stream"},
    )


def _reachable(path: str) -> httpx.Response:
    # Reachable (``/models``), and never an Ollama server (``/api/version``):
    # downloading models is not the evals' business.
    ok = path.endswith("/models")
    return httpx.Response(200 if ok else 404, json={"data": []})


@contextmanager
def _serving(
    handle: Callable[[httpx.Request], httpx.Response],
    problem: Callable[[], Exception | None],
) -> Iterator[None]:
    """Answer every AI provider request with ``handle`` inside the block.

    Patches the HTTP client the provider builds (the seam the test suite's
    ``serve_ai`` fixture uses). The app swallows some failures (a query that
    cannot be embedded falls back to keyword search, a failed chat turn is an
    error event), which would pass as a lower score, so leaving the block with
    a request the recording lacks raises ``StaleRecording`` and one the live
    provider failed raises ``RuntimeError``.
    """
    transport = httpx.MockTransport(handle)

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
        found = problem()
        if found is None:
            raise
        raise found from exc
    finally:
        provider.invalidate_resolved_url()
    found = problem()
    if found is not None:
        raise found


class Cassette:
    """One model's recorded vectors and chat replies.

    ``sample`` asks for another answer to the same chat requests (a model does
    not say the same thing twice): replies are kept per sample. ``on_cost``
    hears what each live reply cost, as it arrives.
    """

    def __init__(
        self,
        directory: Path,
        model: str,
        *,
        live: httpx.Client | None = None,
        embed_live: httpx.Client | None = None,
        sample: int = 0,
        on_cost: Callable[[str, float], None] | None = None,
    ):
        self.model = model
        self._on_cost = on_cost
        self._live = live
        #: Where ``/embeddings`` goes: its own endpoint, else the chat one.
        self._embed_live = embed_live or live
        self._sample = sample
        self._embed_path = directory / f"{slug(model)}.embed.npy"
        self._chat_path = directory / f"{slug(model)}.chat.json"
        self._vectors = self._stored_vectors()
        self._replies = self._stored_replies()
        self._used: set[str] = set()
        self._expected: list[str] = []
        self._misses: list[str] = []
        self._failures: list[str] = []
        #: What the live calls of this run cost, when the provider reports it.
        self.cost_usd = 0.0
        self.tokens = 0
        self.priced = False
        #: One entry per chat reply served in this run: what it cost and how
        #: long the model took when it was recorded (``first_seconds``: until
        #: the first word of a streamed reply).
        self.chat_log: list[dict[str, float]] = []

    def _stored_vectors(self) -> dict[str, np.ndarray]:
        if not self._embed_path.exists():
            return {}
        rows = np.load(self._embed_path)
        return {
            key.decode(): vector
            for key, vector in zip(rows["key"], rows["vector"], strict=True)
        }

    def _stored_replies(self) -> dict[str, dict[str, Any]]:
        if not self._chat_path.exists():
            return {}
        replies: dict[str, dict[str, Any]] = json.loads(
            self._chat_path.read_text(encoding="utf-8")
        )
        return replies

    def has_recording(self) -> bool:
        return bool(self._vectors or self._replies)

    # -- answering -----------------------------------------------------------

    def _post(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        live = self._embed_live if path == "/embeddings" else self._live
        if live is None:
            raise RuntimeError("cassette has no live endpoint")
        for wait in _RETRY_WAITS_SEC:
            resp = live.post(path, json=payload)
            if resp.status_code not in _RETRY_STATUS:
                return resp
            time.sleep(wait)
        return live.post(path, json=payload)

    def _count_usage(self, body: Any) -> None:
        usage = body.get("usage") if isinstance(body, dict) else None
        if isinstance(usage, dict):
            self.tokens += int(usage.get("total_tokens") or 0)
            spent = float(usage.get("cost") or 0.0)
            self.cost_usd += spent
            # Providers other than OpenRouter say nothing of cost.
            self.priced = self.priced or isinstance(usage.get("cost"), int | float)
            if spent > 0 and self._on_cost is not None:
                self._on_cost(self.model, spent)

    def _fetch(self, texts: list[str], params: dict[str, Any]) -> httpx.Response:
        """Ask the live endpoint for the vectors of ``texts`` and keep them."""
        resp = self._post("/embeddings", {**params, "input": texts})
        body = resp.json() if resp.is_success else None
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list) or len(rows) != len(texts):
            return httpx.Response(max(resp.status_code, 400), content=resp.content)
        rows.sort(key=lambda row: int(row.get("index", 0)))
        for text, row in zip(texts, rows, strict=True):
            # Stored (and answered) as float16: a live run then scores exactly
            # what its replay will.
            vector = np.asarray(row["embedding"], np.float16)
            self._vectors[_vector_key(params, text)] = vector
        self._count_usage(body)
        return resp

    def expect(self, texts: Iterable[str]) -> None:
        """Name the texts the run is about to embed.

        With a live endpoint, those the recording lacks are fetched in a few
        large requests when the run sends its first one (and with that
        request's parameters), not one at a time. Only a shortcut: a text the
        run sends differently is fetched when it is asked for, and one it never
        sends is not saved.
        """
        self._expected = [text for text in texts if text.strip()]

    def _fetch_expected(self, params: dict[str, Any]) -> None:
        expected, self._expected = self._expected, []
        missing = list(
            dict.fromkeys(
                t for t in expected if _vector_key(params, t) not in self._vectors
            )
        )
        for start in range(0, len(missing), _BATCH_TEXTS):
            batch = missing[start : start + _BATCH_TEXTS]
            if not self._fetch(batch, params).is_success:
                return

    def _embeddings(self, payload: dict[str, Any]) -> httpx.Response:
        params = {k: v for k, v in payload.items() if k != "input"}
        raw = payload["input"]
        texts: list[str] = raw if isinstance(raw, list) else [raw]
        if self._embed_live is not None and self._expected:
            self._fetch_expected(params)
        keys = [_vector_key(params, text) for text in texts]
        missing = list(
            dict.fromkeys(
                t for t, k in zip(texts, keys, strict=True) if k not in self._vectors
            )
        )
        if missing and self._embed_live is None:
            self._misses += missing
            return httpx.Response(503, json={"error": {"message": "not recorded"}})
        if missing:
            resp = self._fetch(missing, params)
            if not resp.is_success:
                self._failures.append(f"HTTP {resp.status_code}: {resp.text[:300]}")
                return resp
        self._used.update(keys)
        data = [
            {"index": i, "embedding": self._vectors[k].astype(np.float64).tolist()}
            for i, k in enumerate(keys)
        ]
        return httpx.Response(200, json={"data": data})

    def _ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The live endpoint's reply to a chat request."""
        started = time.monotonic()
        resp = self._post("/chat/completions", payload)
        seconds = round(time.monotonic() - started, 2)
        body = _json(resp)
        self._count_usage(body)
        reply = _slim_reply(resp.status_code, body)
        return reply | {"usage": _slim_usage(body), "seconds": seconds}

    def _ask_streamed(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The live endpoint's reply to a streamed chat request, read to its
        end: stored whole, with how long the first word took."""
        if self._live is None:
            raise RuntimeError("cassette has no live endpoint")
        for wait in (*_RETRY_WAITS_SEC, None):
            started = time.monotonic()
            with self._live.stream("POST", "/chat/completions", json=payload) as resp:
                if resp.status_code not in _RETRY_STATUS or wait is None:
                    return self._read_stream(resp, started)
                resp.read()
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _read_stream(self, resp: httpx.Response, started: float) -> dict[str, Any]:
        def elapsed() -> float:
            return round(time.monotonic() - started, 2)

        if resp.status_code >= 400:
            resp.read()
            reply = _slim_reply(resp.status_code, _json(resp))
            return reply | {"usage": {}, "seconds": elapsed()}
        parts: list[str] = []
        usage: dict[str, float] = {}
        finish = None
        first = None
        for line in resp.iter_lines():
            if line.startswith("data:"):
                line = line[5:].strip()
            if line == "[DONE]":
                break
            try:
                data = json.loads(line)
            except ValueError:
                continue  # a blank line or a keep-alive comment
            if not isinstance(data, dict):
                continue
            if data.get("error"):
                # The provider gave up part way: an outage, not an answer.
                error = data["error"]
                detail = error.get("message") if isinstance(error, dict) else error
                return {
                    "status": 502,
                    "body": {"error": {"message": str(detail)}},
                    "usage": {},
                    "seconds": elapsed(),
                }
            if data.get("usage"):
                usage = _slim_usage(data)
                self._count_usage(data)
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            choice = choices[0] if isinstance(choices[0], dict) else {}
            piece = (choice.get("delta") or {}).get("content") or ""
            if piece and first is None:
                first = elapsed()
            parts.append(str(piece))
            finish = choice.get("finish_reason") or finish
        choice = {"message": {"content": "".join(parts)}, "finish_reason": finish}
        return {
            "status": 200,
            "body": {"choices": [choice]},
            "usage": usage,
            "seconds": elapsed(),
            "first_seconds": first,
        }

    def _chat(self, payload: dict[str, Any]) -> httpx.Response:
        streamed = bool(payload.get("stream"))
        asked = json.dumps(payload, sort_keys=True)
        key = _key(asked + (f"\n#{self._sample}" if self._sample else ""))
        reply = self._replies.get(key)
        if reply is None and self._live is None:
            self._misses.append(str(payload["messages"][-1].get("content", "")))
            return httpx.Response(503, json={"error": {"message": "not recorded"}})
        if reply is None:
            reply = self._ask_streamed(payload) if streamed else self._ask(payload)
            status = reply["status"]
            if status >= 400 and status not in _REFUSAL_STATUS:
                detail = json.dumps(reply["body"])[:300]
                self._failures.append(f"HTTP {status}: {detail}")
                # Not the status itself: the app would wait out a 429.
                return httpx.Response(502, json=reply["body"])
            self._replies[key] = reply
        self._used.add(key)
        usage = reply.get("usage", {})
        entry = {"cost": usage.get("cost", 0.0), "seconds": reply.get("seconds", 0.0)}
        if reply.get("first_seconds") is not None:
            entry["first_seconds"] = reply["first_seconds"]
        self.chat_log.append(entry)
        if streamed and reply["status"] < 400:
            return _as_stream(reply)
        return httpx.Response(reply["status"], json=reply["body"])

    def answer(self, path: str, payload: dict[str, Any]) -> httpx.Response:
        if path.endswith("/embeddings"):
            return self._embeddings(payload)
        if path.endswith("/chat/completions"):
            return self._chat(payload)
        # A request this cannot record or replay: not something to score past.
        self._misses.append(f"POST {path}")
        return httpx.Response(404, json={})

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return _reachable(request.url.path)
        return self.answer(request.url.path, json.loads(request.content))

    def serving(self) -> AbstractContextManager[None]:
        """Answer every AI provider request from this cassette inside the
        block, whichever model it names (``_serving``)."""
        return _serving(self._handle, self.problem)

    def problem(self) -> Exception | None:
        if self._misses:
            return StaleRecording(self.model, self._misses)
        if self._failures:
            return RuntimeError(f"{self.model}: provider failed: {self._failures[0]}")
        return None

    # -- storing -------------------------------------------------------------

    def save(self, *, prune: bool = True) -> None:
        """Write the recording. Answers the run did not ask for are dropped,
        unless ``prune`` is off: a cache that serves runs with other settings,
        and that keeps what a run going on at the same time has written."""
        if prune:
            vectors = {k: v for k, v in self._vectors.items() if k in self._used}
            replies = {k: v for k, v in self._replies.items() if k in self._used}
        else:
            vectors = self._stored_vectors() | self._vectors
            replies = self._stored_replies() | self._replies
        self._embed_path.parent.mkdir(parents=True, exist_ok=True)
        if vectors:
            dim = len(next(iter(vectors.values())))
            rows = np.zeros(
                len(vectors), dtype=[("key", "S64"), ("vector", np.float16, (dim,))]
            )
            for row, key in zip(rows, sorted(vectors), strict=True):
                row["key"] = key.encode()
                row["vector"] = vectors[key]
            with _replacing(self._embed_path) as out:
                np.save(out, rows)
        else:
            self._embed_path.unlink(missing_ok=True)
        if replies:
            ordered = dict(sorted(replies.items()))
            text = json.dumps(ordered, indent=1, ensure_ascii=False)
            with _replacing(self._chat_path) as out:
                out.write((text + "\n").encode())
        else:
            self._chat_path.unlink(missing_ok=True)


class Deck:
    """The recordings of one run: a cassette per model it talks to, all in one
    folder, each request answered by the cassette of the model it names.

    ``model`` is the one the run tests; ``sample`` asks it (and only it) for
    another answer to the same requests. ``on_cost`` hears what each live
    reply cost and for which model, as it arrives.
    """

    def __init__(
        self,
        directory: Path,
        model: str,
        *,
        live: httpx.Client | None = None,
        embed_live: httpx.Client | None = None,
        sample: int = 0,
        on_cost: Callable[[str, float], None] | None = None,
    ):
        self.model = model
        self._on_cost = on_cost
        self._directory = directory
        self._live = live
        self._embed_live = embed_live
        self._sample = sample
        self._cassettes: dict[str, Cassette] = {}

    def of(self, model: str) -> Cassette:
        if model not in self._cassettes:
            self._cassettes[model] = Cassette(
                self._directory,
                model,
                live=self._live,
                embed_live=self._embed_live,
                sample=self._sample if model == self.model else 0,
                on_cost=self._on_cost,
            )
        return self._cassettes[model]

    @property
    def tested(self) -> Cassette:
        """The cassette of the model the run tests."""
        return self.of(self.model)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return _reachable(request.url.path)
        payload = json.loads(request.content)
        return self.of(str(payload.get("model") or "")).answer(
            request.url.path, payload
        )

    def serving(self) -> AbstractContextManager[None]:
        """Answer every AI provider request from these cassettes inside the
        block (``_serving``)."""
        return _serving(self._handle, self.problem)

    def problem(self) -> Exception | None:
        found = (cassette.problem() for cassette in self._cassettes.values())
        return next((p for p in found if p is not None), None)

    @property
    def cost_usd(self) -> float:
        return sum(cassette.cost_usd for cassette in self._cassettes.values())

    @property
    def costs(self) -> dict[str, float]:
        """What each model it talked to cost (the tested one, a judge, the
        embedding model), by model."""
        return {model: c.cost_usd for model, c in self._cassettes.items()}

    @property
    def tokens(self) -> int:
        return sum(cassette.tokens for cassette in self._cassettes.values())

    def save(self, *, prune: bool = True) -> None:
        for cassette in self._cassettes.values():
            cassette.save(prune=prune)
