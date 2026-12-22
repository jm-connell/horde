"""AI job runners: embed, enrich tags, summarize, chapters, refresh categories."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, NamedTuple

from sqlalchemy import func
from sqlmodel import Session, col, select

from ...context import current
from ...models import (
    AiCategory,
    AiJobKind,
    ChannelCatalogEmbedding,
    ChannelCatalogVideo,
    UserVideoState,
    Video,
    VideoAiMeta,
    VideoTag,
    require_id,
    utcnow,
)
from .. import app_settings, library, media_sidecars
from .. import chapters as chapters_svc
from . import embeddings, help_model, vector_index
from . import text as ai_text
from .provider import (
    get_embed_provider,
    get_llm_provider,
    llm_features_allowed,
    require_llm_chat_model,
    resolve_embed_model,
    resolve_llm_model,
)

logger = logging.getLogger(__name__)

# dispatch() returns None on success, or a short skip reason (job → cancelled).
SkipReason = str


def _parse_json_object(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}


def _unescape_json_string(fragment: str) -> str:
    try:
        text: str = json.loads(f'"{fragment}"')
        return text
    except json.JSONDecodeError:
        return (
            fragment.replace("\\n", "\n")
            .replace("\\r", "\r")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\\\", "\\")
        )


# Keys small chat models sometimes use instead of "summary" (e.g. qwen echoes "system").
_SUMMARY_ALT_KEYS = (
    "summary",
    "text",
    "content",
    "response",
    "message",
    "answer",
    "body",
    "system",
)


def _longest_string_value(data: dict[str, Any]) -> str:
    best = ""
    for value in data.values():
        if isinstance(value, str) and len(value.strip()) > len(best):
            best = value.strip()
    return best


def _extract_summary_text(raw: str) -> str:
    """Pull summary text from model output, including truncated/broken JSON."""
    raw = (raw or "").strip()
    if not raw:
        return ""

    data = _parse_json_object(raw)
    lowered = {str(k).lower(): v for k, v in data.items()} if data else {}
    for key in _SUMMARY_ALT_KEYS:
        value = lowered.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    # Alternate shapes some models use
    paras = data.get("paragraphs")
    if isinstance(paras, list):
        joined = "\n\n".join(
            str(p).strip() for p in paras if isinstance(p, str) and p.strip()
        )
        if joined:
            return joined
    # Any other single / longest string field in a parsed object
    if data:
        fallback = _longest_string_value(data)
        if fallback:
            return fallback

    # Closed string value under a known key (including wrong-key responses)
    for key in _SUMMARY_ALT_KEYS:
        match = re.search(
            rf'"{re.escape(key)}"\s*:\s*"((?:[^"\\]|\\.)*)"',
            raw,
            re.DOTALL | re.IGNORECASE,
        )
        if match:
            text = _unescape_json_string(match.group(1)).strip()
            if text:
                return text

    # Truncated mid-string: {"summary"|"system"|...: "partial text...
    for key in _SUMMARY_ALT_KEYS:
        match = re.search(
            rf'"{re.escape(key)}"\s*:\s*"(.*)\Z',
            raw,
            re.DOTALL | re.IGNORECASE,
        )
        if match:
            frag = match.group(1)
            # Drop a trailing incomplete escape or closing junk
            frag = re.sub(r'\\(["\\/bfnrtu]?)\Z', "", frag)
            frag = re.sub(r'"\s*\}?\s*\Z', "", frag)
            text = _unescape_json_string(frag).strip()
            if text:
                return text

    # Prose reply (no JSON wrapper)
    if not raw.lstrip().startswith("{"):
        return raw

    return ""


def run_embed_video(session: Session, video_id: int | None) -> SkipReason | None:
    if video_id is None:
        raise RuntimeError("embed_video requires video_id")
    ok = embeddings.embed_video(session, video_id)
    if ok:
        return None
    video = session.get(Video, video_id)
    if video is None:
        return "video_missing"
    if video.needs_review:
        return "needs_review"
    if get_embed_provider() is None:
        raise RuntimeError("No embedding provider is reachable (Settings → AI)")
    return "embed_skipped"


def run_embed_catalog_video(
    session: Session, catalog_video_id: int | None
) -> SkipReason | None:
    if catalog_video_id is None:
        raise RuntimeError("embed_catalog_video requires catalog_video_id")
    video = session.get(ChannelCatalogVideo, catalog_video_id)
    if video is None:
        return "catalog_video_missing"
    provider = get_embed_provider()
    if provider is None:
        raise RuntimeError("No embedding provider is reachable (Settings → AI)")
    model = resolve_embed_model(provider)
    from .. import channel_catalog

    digest = channel_catalog.catalog_content_hash(video)
    existing = session.exec(
        select(ChannelCatalogEmbedding).where(
            ChannelCatalogEmbedding.catalog_video_id == catalog_video_id
        )
    ).first()
    if existing is not None and existing.content_hash == digest:
        return None
    doc = channel_catalog.catalog_document(video)
    if not doc.strip():
        return "empty_document"
    existing_id = existing.id if existing is not None else None
    # Release the job Session before AI usage is written on another connection.
    session.commit()
    vec = provider.embed(doc, model, usage_kind="embed")
    if existing_id is None:
        existing = ChannelCatalogEmbedding(catalog_video_id=catalog_video_id)
    else:
        existing = session.get(ChannelCatalogEmbedding, existing_id)
        if existing is None:
            existing = ChannelCatalogEmbedding(catalog_video_id=catalog_video_id)
    existing.model = model
    existing.dim = len(vec)
    existing.vector = embeddings.pack_vector(vec)
    existing.content_hash = digest
    existing.updated_at = utcnow()
    session.add(existing)
    session.commit()
    current().discovery.vectors.changed()
    return None


def _tag_norm_key(tag: str) -> str:
    """Normalize for near-duplicate comparison (case + light plural folding)."""
    words = re.sub(r"[^a-z0-9\s]", " ", tag.lower()).split()
    folded: list[str] = []
    for w in words:
        if len(w) > 3 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("ses"):
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        folded.append(w)
    return " ".join(folded)


def _is_near_duplicate(tag: str, seen_norms: set[str]) -> bool:
    key = _tag_norm_key(tag)
    if not key:
        return True
    if key in seen_norms:
        return True
    # Token-set equality (order-independent)
    tokens = frozenset(key.split())
    return any(frozenset(existing.split()) == tokens for existing in seen_norms)


_TAG_VOCABULARY_SIZE = 60


def _library_tag_vocabulary(session: Session, *, exclude: list[str]) -> list[str]:
    """The library's most used tags (on two or more videos), most used first."""
    skip = {t.lower() for t in exclude}
    uses = func.count(func.distinct(VideoTag.video_id))
    rows = session.exec(
        select(VideoTag.tag, uses)
        .group_by(col(VideoTag.tag))
        .having(uses >= 2)
        .order_by(uses.desc(), col(VideoTag.tag))
        .limit(_TAG_VOCABULARY_SIZE + len(skip))
    ).all()
    return [tag for tag, _n in rows if tag.lower() not in skip][:_TAG_VOCABULARY_SIZE]


def run_enrich_tags(session: Session, video_id: int | None) -> SkipReason | None:
    if video_id is None:
        raise RuntimeError("enrich_tags requires video_id")
    ai = app_settings.ai_settings()
    if not ai.get("enrich_tags", True):
        return "enrich_tags_disabled"

    video = session.get(Video, video_id)
    if video is None:
        return "video_missing"
    if video.needs_review:
        return "needs_review"

    meta = session.get(VideoAiMeta, video_id)
    if meta is not None and meta.tags_locked:
        return "tags_locked"

    provider = get_llm_provider()
    if provider is None:
        raise RuntimeError("No AI chat provider is reachable (Settings → AI)")
    chat_model = resolve_llm_model(provider)
    missing = require_llm_chat_model(provider, chat_model)
    if missing:
        raise RuntimeError(missing)

    existing = library.parse_tags(video.tags)
    vocabulary = _library_tag_vocabulary(session, exclude=existing)
    prompt = ai_text.tag_enrich_prompt(video, existing, vocabulary)
    session.commit()
    raw = provider.chat(
        prompt,
        chat_model,
        system=(
            "You are a tagging assistant. Reply with JSON only. "
            "Return as many useful non-duplicate tags as needed (typically 3-12), "
            "not just one. Include a remove list for poor existing tags when needed."
        ),
        usage_kind="tags",
        video_id=video_id,
        think=False,
    )
    data = _parse_json_object(raw)
    suggested_raw = data.get("tags")
    suggested = suggested_raw if isinstance(suggested_raw, list) else []
    remove_value = data.get("remove")
    remove_raw = remove_value if isinstance(remove_value, list) else []

    if meta is None:
        meta = VideoAiMeta(video_id=video_id)
    user_tags = library.parse_tags(meta.user_tags) if meta.user_tags else []
    prev_ai = library.parse_tags(meta.ai_tags) if meta.ai_tags else []
    user_keys = {t.lower() for t in user_tags}
    ai_keys = {t.lower() for t in prev_ai}

    remove_keys: set[str] = set()
    for tag in remove_raw:
        if not isinstance(tag, str):
            continue
        cleaned = tag.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        # Only strip AI-originated tags; never remove user tags.
        if key in ai_keys and key not in user_keys:
            remove_keys.add(key)

    merged = [t for t in existing if t.lower() not in remove_keys]
    canonical = {t.lower(): t for t in reversed(vocabulary)}
    seen = {t.lower() for t in merged}
    seen_norms = {_tag_norm_key(t) for t in merged}
    added_ai: list[str] = []
    for tag in suggested:
        if not isinstance(tag, str):
            continue
        cleaned = tag.strip()
        if not cleaned or len(cleaned) > 40:
            continue
        # "gaming" when the library says "Gaming": keep the library's spelling.
        cleaned = canonical.get(cleaned.lower(), cleaned)
        key = cleaned.lower()
        if key in seen or _is_near_duplicate(cleaned, seen_norms):
            continue
        seen.add(key)
        seen_norms.add(_tag_norm_key(cleaned))
        merged.append(cleaned)
        added_ai.append(cleaned)
        if len(merged) >= 24:
            break

    video.tags = library.dump_tags(merged)
    session.add(video)
    next_ai = [t for t in prev_ai if t.lower() not in remove_keys]
    prev_seen = {t.lower() for t in next_ai}
    for tag in added_ai:
        if tag.lower() not in prev_seen:
            next_ai.append(tag)
            prev_seen.add(tag.lower())
    meta.ai_tags = library.dump_tags(next_ai)
    meta.tags_enriched_at = utcnow()
    meta.updated_at = utcnow()
    session.add(meta)
    session.commit()
    media_sidecars.refresh(video_id)
    return None


class SummaryResult(NamedTuple):
    text: str
    length: str
    cost: float | None
    model: str | None


def generate_summary(
    video: Video,
    *,
    subtitle_text: str | None = None,
    usage_video_id: int | None = None,
    log_id: str = "",
) -> SummaryResult:
    """Ask the LLM for a summary of ``video`` (a library row or a transient one).

    ``subtitle_text`` replaces the captions read from the video's subtitle files,
    for a stream whose captions were never downloaded. The caller checks the
    feature settings and persists the result.
    """
    ai = app_settings.ai_settings()
    provider = get_llm_provider()
    if provider is None:
        raise SummarizeError(
            "No AI chat provider is reachable (Settings → AI)", status_code=503
        )
    chat_model = resolve_llm_model(provider)
    missing = require_llm_chat_model(provider, chat_model)
    if missing:
        raise SummarizeError(missing, status_code=503)

    length = ai_text.normalize_summary_length(ai.get("summary_length"))
    max_chars = ai_text.summary_max_chars(length)
    min_words, max_words = ai_text.summary_word_bounds(length)
    prompt = ai_text.summary_prompt(video, length=length, subtitle_text=subtitle_text)
    system = ai_text.summary_system_prompt(length)
    num_predict = ai_text.summary_num_predict(length)
    # Longer videos / higher num_predict need more than the default 120s chat timeout.
    _SUMMARIZE_TIMEOUT = 300.0

    raw = ""
    summary = ""
    total_cost = 0.0
    saw_cost = False

    def _accumulate_cost() -> None:
        nonlocal total_cost, saw_cost
        cost = getattr(provider, "last_cost", None)
        if isinstance(cost, (int, float)):
            total_cost += float(cost)
            saw_cost = True

    for attempt in range(2):
        # Attempt 0: JSON schema so empty `{  }` is invalid.
        # Attempt 1: unconstrained — Gemini 2.5 / small local models often
        # emit `{  }` under json_object on long caption prompts.
        use_schema = attempt == 0
        raw = provider.chat(
            prompt,
            chat_model,
            system=system,
            num_predict=num_predict,
            timeout=_SUMMARIZE_TIMEOUT,
            format=ai_text.SUMMARY_JSON_SCHEMA if use_schema else None,
            temperature=0.2 if use_schema else 0.5,
            usage_kind="summary",
            video_id=usage_video_id,
            # Thinking counts against num_predict: a thinking model spent the
            # whole limit on it and the summary came back cut short or empty.
            think=False,
        )
        _accumulate_cost()
        summary = _extract_summary_text(raw)
        if summary:
            break
        logger.warning(
            "summarize empty for %s length=%s attempt=%s raw_len=%s raw_prefix=%r",
            log_id,
            length,
            attempt + 1,
            len(raw or ""),
            (raw or "")[:240],
        )
    if not summary:
        raise SummarizeError("Model returned an empty summary", status_code=502)

    # Small models often ignore word-count targets; append continuations until
    # we hit min_words (rewrite-in-place fails too often on 3B models).
    words = ai_text.count_words(summary)
    for _cont_i in range(2):
        if words >= min_words:
            break
        need = max(80, min_words - words)
        continue_prompt = ai_text.summary_continue_prompt(
            video,
            summary,
            length=length,
            need_words=need,
            subtitle_text=subtitle_text,
        )
        cont_raw = provider.chat(
            continue_prompt,
            chat_model,
            system=system,
            num_predict=num_predict,
            timeout=_SUMMARIZE_TIMEOUT,
            temperature=0.5,
            format=ai_text.SUMMARY_JSON_SCHEMA,
            usage_kind="summary",
            video_id=usage_video_id,
            think=False,
        )
        _accumulate_cost()
        continuation = _extract_summary_text(cont_raw)
        cont_words = ai_text.count_words(continuation)
        if cont_words < 40:
            logger.info(
                "summarize continue too short %s length=%s "
                "before=%s cont=%s raw_prefix=%r",
                log_id,
                length,
                words,
                cont_words,
                (cont_raw or "")[:200],
            )
            break
        summary = f"{summary.rstrip()}\n\n{continuation.strip()}"
        words = ai_text.count_words(summary)

    cleaned = ai_text.format_summary_paragraphs(summary, length=length)
    # Soft trim when the model overshoots the length setting.
    if ai_text.count_words(cleaned) > max_words:
        cleaned = ai_text.trim_to_max_words(cleaned, max_words)
        cleaned = ai_text.format_summary_paragraphs(cleaned, length=length)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
        cleaned = ai_text.format_summary_paragraphs(cleaned, length=length)
    if not cleaned:
        raise SummarizeError("Model returned an empty summary", status_code=502)

    return SummaryResult(
        cleaned,
        length,
        round(total_cost, 8) if saw_cost else None,
        (chat_model or "").strip() or None,
    )


class SummarizeError(Exception):
    """User-facing summarize failure with an HTTP-ish status hint."""

    def __init__(
        self, message: str, *, status_code: int = 400, code: str | None = None
    ):
        super().__init__(message)
        self.status_code = status_code
        #: Machine-readable reason for the error envelope (stream AI routes).
        self.code = code


def run_summarize(session: Session, video_id: int, *, force: bool = False) -> str:
    ai = app_settings.ai_settings()
    allowed, reason = llm_features_allowed()
    if not allowed:
        code = 409 if ai.get("paused") else 400
        raise SummarizeError(reason or "AI is disabled", status_code=code)
    if not ai.get("ai_summaries", True):
        raise SummarizeError("AI video summaries are disabled", status_code=400)

    video = session.get(Video, video_id)
    if video is None:
        raise SummarizeError("Video not found", status_code=404)
    if video.needs_review:
        raise SummarizeError("Video is still in review", status_code=400)
    if not ai_text.has_subtitle_text(video):
        raise SummarizeError(
            "Summaries require downloaded subtitles for this video",
            status_code=400,
        )

    meta = session.get(VideoAiMeta, video_id)
    if not force and meta is not None and meta.summary and str(meta.summary).strip():
        return str(meta.summary).strip()

    session.commit()
    result = generate_summary(
        video, usage_video_id=video_id, log_id=f"video_id={video_id}"
    )
    if meta is None:
        meta = VideoAiMeta(video_id=video_id)
    meta.summary = result.text
    meta.summary_length = result.length
    meta.summary_cost = result.cost
    meta.summary_model = result.model
    meta.updated_at = utcnow()
    session.add(meta)
    session.commit()
    return result.text


class ChaptersError(Exception):
    """User-facing chapter generation failure with an HTTP-ish status hint."""

    def __init__(
        self, message: str, *, status_code: int = 400, code: str | None = None
    ):
        super().__init__(message)
        self.status_code = status_code
        #: Machine-readable reason for the error envelope (stream AI routes).
        self.code = code


_CHAPTER_SKIP_MESSAGES = {
    "description_chapters": "Video description already has chapters",
    "source_chapters": "Source already provides chapters",
    "already_generated": "Chapters already generated",
    "previously_skipped": "Chapter generation was skipped for this video",
    "no_subtitles": "Chapters require downloaded subtitles for this video",
    "too_short": "Video is shorter than 3 minutes",
    "music_like": "Captions look like music or lyrics",
    "no_breaks": "No clear chapter breaks in this video",
}

_CHAPTERS_TIMEOUT = 300.0
# Room for 30 parts, their start times, and a model that thinks anyway.
_CHAPTERS_NUM_PREDICT = 2000


def generate_chapters(
    video: Video,
    cues: list[tuple[float, str]],
    *,
    usage_video_id: int | None = None,
    log_id: str = "",
) -> list[dict]:
    """Ask the LLM for chapters of ``video`` from its timed caption ``cues``.

    ``video`` may be a transient row (a stream). The caller runs the skip checks
    and persists the result.
    """
    ai = app_settings.ai_settings()
    provider = get_llm_provider()
    if provider is None:
        raise ChaptersError(
            "No AI chat provider is reachable (Settings → AI)", status_code=503
        )
    chat_model = resolve_llm_model(provider)
    missing = require_llm_chat_model(provider, chat_model)
    if missing:
        raise ChaptersError(missing, status_code=503)

    max_chars = chapters_svc.transcript_char_cap(
        ai.get("workload_profile"),
        hosted=not help_model.stays_local(
            getattr(provider, "connection", None), chat_model
        ),
    )
    sections = chapters_svc.transcript_sections(cues, max_chars=max_chars)
    if not sections:
        raise ChaptersError(
            "Chapters require downloaded subtitles for this video",
            status_code=400,
        )
    system = chapters_svc.chapters_system_prompt()
    all_lines = [line for lines in sections for line in lines]

    def ask(lines: list[tuple[float, str]], **scope: Any) -> list[dict] | None:
        """The parts the model finds in ``lines``; None when its reply is unusable."""
        prompt = chapters_svc.chapters_prompt(
            video,
            lines,
            limit=chapters_svc.section_chapter_limit(
                lines, len(all_lines), video.duration_sec
            ),
            **scope,
        )
        for attempt in range(2):
            use_schema = attempt == 0
            raw = provider.chat(
                prompt,
                chat_model,
                system=system,
                num_predict=_CHAPTERS_NUM_PREDICT,
                timeout=_CHAPTERS_TIMEOUT,
                format=chapters_svc.CHAPTERS_JSON_SCHEMA if use_schema else None,
                temperature=0.2 if use_schema else 0.4,
                usage_kind="chapters",
                video_id=usage_video_id,
                think=False,
            )
            parts = chapters_svc.section_chapters(
                chapters_svc.chapters_from_model_output(raw), lines
            )
            if parts:
                return parts
            logger.warning(
                "chapters unusable for %s (%s) attempt=%s raw_len=%s raw_prefix=%r",
                log_id,
                scope or "whole video",
                attempt + 1,
                len(raw or ""),
                (raw or "")[:240],
            )
        return None

    found: list[dict] = []
    for number, lines in enumerate(sections, start=1):
        previous_title = str(found[-1]["title"]) if found else None
        parts = ask(
            lines, section=(number, len(sections)), previous_title=previous_title
        )
        if parts is None:
            # No stand-in: markers made up from the captions look like
            # chapters and tell the viewer nothing.
            raise ChaptersError("Model returned unusable chapters", status_code=502)
        if chapters_svc.same_title(parts[0]["title"], previous_title):
            del parts[0]  # the section opens still in the previous chapter
        found.extend(parts)
    no_breaks = ChaptersError(
        _CHAPTER_SKIP_MESSAGES["no_breaks"], status_code=400, code="no_breaks"
    )
    if len(found) < 2:
        # The model read the video and found one part: an answer, not a failure.
        raise no_breaks
    cleaned = chapters_svc.snap_and_validate(found, cues, video.duration_sec)

    # A second look at each very long chapter, on its own. It may stay whole.
    split: list[dict] = []
    gap = chapters_svc.min_segment_sec(video.duration_sec)
    for index, end in chapters_svc.long_chapters(cleaned, video.duration_sec):
        chapter = cleaned[index]
        lines = [ln for ln in all_lines if chapter["start_sec"] <= ln[0] < end]
        if not lines or len(chapters_svc.render_transcript(lines)) > max_chars:
            continue
        parts = ask(lines, within=str(chapter["title"])) or []
        later = [p for p in parts[1:] if p["start_sec"] - chapter["start_sec"] >= gap]
        if later:
            chapter["title"] = parts[0]["title"]
            split.extend(later)
    if split:
        cleaned = chapters_svc.snap_and_validate(
            cleaned + split, cues, video.duration_sec
        )

    if not cleaned:
        raise no_breaks
    return cleaned


def run_chapters(session: Session, video_id: int, *, force: bool = False) -> list[dict]:
    ai = app_settings.ai_settings()
    allowed, reason = llm_features_allowed()
    if not allowed:
        code = 409 if ai.get("paused") else 400
        raise ChaptersError(reason or "AI is disabled", status_code=code)
    if not ai.get("ai_chapters", True):
        raise ChaptersError("AI video chapters are disabled", status_code=400)

    video = session.get(Video, video_id)
    if video is None:
        raise ChaptersError("Video not found", status_code=404)
    if video.needs_review:
        raise ChaptersError("Video is still in review", status_code=400)

    meta = session.get(VideoAiMeta, video_id)
    cues = chapters_svc.load_timed_cues(video)
    skip = chapters_svc.skip_reason(video, meta, force=force, cues=cues)
    if skip == "already_generated" and meta is not None:
        return chapters_svc.ai_chapters_for(meta)

    if skip:
        if chapters_svc.persist_skip_reason(skip):
            if meta is None:
                meta = VideoAiMeta(video_id=video_id)
            meta.chapters_skip_reason = skip
            meta.updated_at = utcnow()
            session.add(meta)
            session.commit()
        raise ChaptersError(
            _CHAPTER_SKIP_MESSAGES.get(skip, skip.replace("_", " ")),
            status_code=400,
        )

    session.commit()
    try:
        cleaned = generate_chapters(
            video, cues, usage_video_id=video_id, log_id=f"video_id={video_id}"
        )
    except ChaptersError as exc:
        if (
            exc.code == "no_breaks"
            and meta is not None
            and chapters_svc.ai_chapters_for(meta)
        ):
            # Regenerate found a single part: the old markers do not stand.
            meta.chapters = None
            meta.updated_at = utcnow()
            session.add(meta)
            session.commit()
        raise
    if meta is None:
        meta = VideoAiMeta(video_id=video_id)
    meta.chapters = chapters_svc.dump_chapter_list(cleaned)
    meta.chapters_skip_reason = None
    meta.updated_at = utcnow()
    session.add(meta)
    session.commit()
    return cleaned


def _category_sample_videos(session: Session, *, limit: int = 100) -> list[Video]:
    """Mix recent watches, recent adds, and channel-stratified fill."""
    from collections import defaultdict

    from sqlalchemy import nullslast

    used: set[int] = set()
    out: list[Video] = []
    watch_cap = 35
    add_cap = 35

    def _take(videos: list[Video], cap: int) -> None:
        for video in videos:
            if len(out) >= limit or cap <= 0:
                return
            if video.id is None or video.id in used:
                continue
            if not (video.title or "").strip():
                continue
            used.add(video.id)
            out.append(video)
            cap -= 1

    # Categories are shared across users, so "recently watched" is the latest
    # watch by anyone (max over users), not any one person's history.
    latest_watch = func.max(UserVideoState.last_watched_at)
    watched = session.exec(
        select(Video)
        .join(UserVideoState, col(UserVideoState.video_id) == col(Video.id))
        .where(
            Video.needs_review == False,  # noqa: E712 - SQL column comparison, not a Python truth test
            col(UserVideoState.last_watched_at).is_not(None),
        )
        .group_by(col(Video.id))
        .order_by(latest_watch.desc())
        .limit(watch_cap * 2)
    ).all()
    _take(list(watched), watch_cap)

    recent = session.exec(
        select(Video)
        .where(Video.needs_review == False)  # noqa: E712 - SQL column comparison, not a Python truth test
        .order_by(nullslast(col(Video.added_at).desc()))
        .limit(add_cap * 2)
    ).all()
    _take(list(recent), add_cap)

    if len(out) >= limit:
        return out

    rest = session.exec(
        select(Video)
        .where(Video.needs_review == False)  # noqa: E712 - SQL column comparison, not a Python truth test
        .order_by(nullslast(col(Video.added_at).desc()))
    ).all()
    by_channel: dict[str, list[Video]] = defaultdict(list)
    for video in rest:
        if video.id is None or video.id in used:
            continue
        if not (video.title or "").strip():
            continue
        key = (video.channel or "").strip() or "(unknown)"
        by_channel[key].append(video)

    channels = sorted(
        by_channel.keys(),
        key=lambda c: (-len(by_channel[c]), c.lower()),
    )
    # Round-robin one video per channel until filled.
    while len(out) < limit:
        progressed = False
        for channel in channels:
            bucket = by_channel[channel]
            while bucket:
                video = bucket.pop(0)
                if video.id is None or video.id in used:
                    continue
                used.add(video.id)
                out.append(video)
                progressed = True
                break
            if len(out) >= limit:
                break
        if not progressed:
            break

    return out


class CategoryProposal(NamedTuple):
    name: str
    blurb: str
    # 1-based numbers of the sample videos the model said belong here.
    examples: list[int]


def _parse_category_examples(raw: Any) -> list[int]:
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        if isinstance(item, str) and item.strip().lstrip("[").rstrip("]").isdecimal():
            item = int(item.strip().lstrip("[").rstrip("]"))
        if isinstance(item, int) and item > 0 and item not in out:
            out.append(item)
    return out


def _parse_category_items(raw_items: list[Any]) -> list[CategoryProposal]:
    """Normalize the LLM category list to proposals."""
    cleaned: list[CategoryProposal] = []
    seen: set[str] = set()
    seen_norms: set[str] = set()
    for item in raw_items:
        name = ""
        blurb = ""
        examples: list[int] = []
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            raw_name = item.get("name")
            if isinstance(raw_name, str):
                name = raw_name
            raw_blurb = item.get("blurb")
            if isinstance(raw_blurb, str):
                blurb = raw_blurb
            examples = _parse_category_examples(item.get("examples"))
        else:
            continue
        label = " ".join(name.strip().split())
        if not label or len(label) > 40:
            continue
        key = label.lower()
        if key in seen or _is_near_duplicate(label, seen_norms):
            continue
        about = " ".join(blurb.strip().split())
        if len(about) > 120:
            about = about[:120].rstrip()
        seen.add(key)
        seen_norms.add(_tag_norm_key(label))
        cleaned.append(CategoryProposal(label, about, examples))
        if len(cleaned) >= 15:
            break
    return cleaned


_CATEGORY_MIN_LABELLED_EXAMPLES = 2
_CATEGORY_MAX_EXAMPLES = 8


def run_refresh_categories(session: Session, _video_id: int | None = None) -> None:
    embed_provider = get_embed_provider()
    if embed_provider is None:
        raise RuntimeError("No embedding provider is reachable (Settings → AI)")
    llm = get_llm_provider()
    if llm is None:
        raise RuntimeError("No AI chat provider is reachable (Settings → AI)")
    ai = app_settings.ai_settings()
    # One request per refresh over the whole library that must keep to its
    # format: the Assistant model, not the cheap one that summarizes every video.
    # Read as saved: picking (and pulling) a bigger local model is not a
    # background job's call.
    model = help_model.configured_model()
    embed_model = resolve_embed_model(embed_provider)
    from .provider import ensure_models

    missing = require_llm_chat_model(llm, model)
    if missing:
        raise RuntimeError(missing)
    if not embed_provider.has_model(embed_model):
        if ai.get("auto_pull_models", True):
            ensure_models()
        raise RuntimeError("Embed model not available (download may be in progress)")

    from . import workload as ai_workload

    runtime = ai_workload.resolve_runtime(ai.get("workload_profile"))
    videos = _category_sample_videos(session, limit=runtime.invent_sample_size)
    titled = [v for v in videos if (v.title or "").strip()]
    if len(titled) < 3:
        return

    use_subs = bool(ai.get("use_subtitles", True))
    # Sample order is watches → adds → stratified. Reverse before budgeting so
    # trim-from-end drops binge-prone watches first and keeps channel diversity.
    prompt_videos = list(reversed(titled))
    entries = [
        ai_text.category_sample_entry(
            v,
            use_subtitles=use_subs,
            desc_chars=runtime.invent_desc_chars,
            sub_chars=runtime.invent_sub_chars,
        )
        for v in prompt_videos
    ]
    entries = ai_text.bound_category_entries(
        entries, budget=runtime.invent_budget_chars
    )
    # Prompt number n (1-based) is prompt_videos[n - 1]; trimming keeps a prefix.
    numbered_ids = [require_id(v) for v in prompt_videos[: len(entries)]]
    titled_ids = [v.id for v in titled if v.id is not None]
    session.commit()

    raw = llm.chat(
        ai_text.category_prompt(entries),
        model,
        system=ai_text.category_system_prompt(),
        usage_kind="categories",
        # A thinking model reasoned for two minutes over a small sample, past
        # the request timeout.
        think=False,
    )
    data = _parse_json_object(raw)
    categories_value = data.get("categories")
    raw_cats = categories_value if isinstance(categories_value, list) else []
    cleaned = _parse_category_items(raw_cats)

    centroids = vector_index.profile_vectors(session, titled_ids)

    def labelled(proposal: CategoryProposal) -> list[int]:
        ids = [numbered_ids[n - 1] for n in proposal.examples if n <= len(numbered_ids)]
        return [vid for vid in ids if vid in centroids]

    # When the model followed the format, a category it could not back with
    # sample videos is a guess: drop it. Small models that ignore the examples
    # field fall back to picking examples by embedding below.
    if sum(1 for p in cleaned if labelled(p)) * 2 >= len(cleaned):
        cleaned = [
            p for p in cleaned if len(labelled(p)) >= _CATEGORY_MIN_LABELLED_EXAMPLES
        ]
    # Need a few solid chips before wiping the existing table.
    if len(cleaned) < 3:
        return

    example_min = 0.28
    prepared: list[tuple[str, str | None, list[float]]] = []
    for proposal in cleaned:
        name, blurb = proposal.name, proposal.blurb
        example_ids = labelled(proposal)[:_CATEGORY_MAX_EXAMPLES]
        if len(example_ids) < _CATEGORY_MIN_LABELLED_EXAMPLES:
            provisional = ai_text.category_embed_text(name, blurb)
            q = embed_provider.embed(provisional, embed_model, usage_kind="embed")
            ranked = sorted(
                (
                    (score, vid)
                    for vid, cent in centroids.items()
                    if (score := embeddings.cosine(q, cent)) >= example_min
                ),
                reverse=True,
            )
            example_ids = [vid for _, vid in ranked[:5]]
        example_titles: list[str] = []
        for vid in example_ids[:5]:
            video = session.get(Video, vid)
            if video is not None and (video.title or "").strip():
                example_titles.append((video.title or "").strip())
        doc = ai_text.category_embed_text(name, blurb, example_titles=example_titles)
        text_vec = embed_provider.embed(doc, embed_model, usage_kind="embed")
        cent = embeddings.mean_vectors([centroids[vid] for vid in example_ids])
        if cent is None:
            store_vec = embeddings.l2_normalize(text_vec)
        else:
            # Videos are matched on their profile vectors, so the examples'
            # centroid (same space) carries more weight than the label text.
            store_vec = embeddings.blend_vectors(text_vec, cent, weight_a=0.4)
        prepared.append((name, blurb or None, store_vec))

    existing = session.exec(select(AiCategory)).all()
    for row in existing:
        session.delete(row)
    for cat_name, cat_blurb, cat_vec in prepared:
        session.add(
            AiCategory(
                name=cat_name,
                blurb=cat_blurb,
                embedding=embeddings.pack_vector(cat_vec),
                dim=len(cat_vec),
                model=embed_model,
                updated_at=utcnow(),
            )
        )
    session.commit()


def dispatch(
    session: Session,
    kind: AiJobKind,
    video_id: int | None,
    *,
    catalog_video_id: int | None = None,
    kb_channel_id: int | None = None,
) -> SkipReason | None:
    """Run a job. Returns None on success, or a skip reason (caller → cancelled)."""
    if kind == AiJobKind.embed_kb_channel:
        from ..knowledge import embed as kb_embed

        if kb_channel_id is None:
            return "no channel"
        return kb_embed.embed_channel_batch(session, kb_channel_id)
    if kind == AiJobKind.embed_video:
        return run_embed_video(session, video_id)
    if kind == AiJobKind.embed_catalog_video:
        return run_embed_catalog_video(session, catalog_video_id)
    if kind == AiJobKind.enrich_tags:
        return run_enrich_tags(session, video_id)
    if kind == AiJobKind.refresh_categories:
        run_refresh_categories(session, video_id)
        return None
    if kind == AiJobKind.summarize:
        if video_id is None:
            return "no video"
        try:
            run_summarize(session, video_id, force=False)
        except SummarizeError as exc:
            if exc.status_code in (400, 404):
                return str(exc)[:200]
            raise
        return None
    if kind == AiJobKind.chapters:
        if video_id is None:
            return "no video"
        try:
            run_chapters(session, video_id, force=False)
        except ChaptersError as exc:
            if exc.status_code in (400, 404):
                return str(exc)[:200]
            raise
        return None
    raise RuntimeError(f"Unknown AI job kind: {kind}")
