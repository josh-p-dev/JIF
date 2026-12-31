"""Video-capable temporal judge evaluator for JIF reaction clips."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from smartscript_depot.multimodal.video_judge import (
    VideoBackendDescriptor,
    assert_video_capable_backend,
    evaluate_video_judge,
)

from jif.contracts import VisualRubric
from jif.stores.base import ReactionClip, StorePermissionError, assert_store_allows
from jif.stores.giphy_native import GiphyNativeStore

_TEMPORAL_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bpause\b",
        r"\bslow(?:ly)?\b",
        r"\bnod(?:ding|s)?\b",
        r"\beye[- ]?roll(?:ing|s)?\b",
        r"\bbuild[- ]?up\b",
        r"\bescalat(?:e|es|ed|ing|ion)\b",
        r"\bfreez(?:e|es|ing)\b",
        r"\bloop(?:s|ing)?\b",
        r"\bbeats?\b",
        r"\breaction arc\b",
        r"\bturn(?:s|ing)?\b",
        r"\bzoom(?:s|ing)?\b",
        r"\bblink(?:s|ing)?\b",
        r"\bwait(?:s|ing)?\b",
        r"\bbefore\b",
        r"\bthen\b",
    )
)

_NUMERIC_SCORE_RE = re.compile(r"(?<!\d)(?:1(?:\.0+)?|0(?:\.\d+)?)(?!\d)")


def default_openrouter_video_backend() -> VideoBackendDescriptor:
    """Return the default OpenRouter Gemini video-capable backend descriptor."""
    backend = VideoBackendDescriptor(
        kind="http",
        name="openrouter-gemini-video",
        model=os.environ.get("JIF_VIDEO_JUDGE_MODEL", "google/gemini-3.8-flash"),
        endpoint="https://openrouter.ai/api/v1/chat/completions",
        api_key_env="OPENROUTER_API_KEY",
        price_floor=False,
    )
    assert_video_capable_backend(backend)
    return backend


def needs_temporal_judge(query: str, rubrics: Sequence[VisualRubric]) -> bool:
    """Return True when query or rubrics reference temporal reaction beats."""
    texts: list[str] = [query]
    for rubric in rubrics:
        texts.append(rubric.facet)
        texts.append(rubric.question)
        texts.extend(rubric.levels)
    combined = " ".join(t for t in texts if t)
    return any(pattern.search(combined) for pattern in _TEMPORAL_PATTERNS)


@dataclass(frozen=True)
class TemporalJudgment:
    """Normalized result from temporal video judging of a reaction clip."""

    clip_id: str
    score: float
    verdict: str
    mode: str
    backend_name: str
    model: str
    reason: str | None = None


def _assert_ai_infer_allowed(clip: ReactionClip, store: Any) -> None:
    """Fail closed before touching media if the clip or store disallows AI inference."""
    if clip.store_id.lower().startswith("giphy"):
        raise StorePermissionError(
            f"Clip {clip.clip_id!r} belongs to GIPHY store {clip.store_id!r} "
            "and must not be sent to AI video judging."
        )
    if isinstance(store, GiphyNativeStore):
        raise StorePermissionError(
            "GiphyNativeStore clips must not be sent to AI video judging."
        )
    if store is not None:
        assert_store_allows(store, "can_ai_infer")


def _build_temporal_prompt(
    clip: ReactionClip,
    query: str,
    rubrics: Sequence[VisualRubric],
) -> str:
    lines = [
        "Evaluate whether this reaction clip matches the requested temporal reaction.",
        f"Query: {query}",
    ]
    if clip.title:
        lines.append(f"Clip title: {clip.title}")
    if rubrics:
        lines.append("Rubrics:")
        for rubric in rubrics:
            levels = ", ".join(rubric.levels)
            lines.append(f"- {rubric.facet}: {rubric.question} [{levels}]")
    lines.append(
        "Respond with a concise verdict (strong, match, partial, weak, no) or a 0.0-1.0 score."
    )
    return "\n".join(lines)


def _verdict_to_score(verdict: str) -> float:
    """Map a text verdict or numeric score string to a float in [0.0, 1.0]."""
    text = (verdict or "").strip().lower()
    if not text:
        return 0.5
    if any(token in text for token in ("strong", "perfect", "excellent")):
        return 1.0
    if any(token in text for token in ("match", "yes", "pass", "good")):
        return 0.85
    if any(token in text for token in ("partial", "mixed", "maybe")):
        return 0.5
    if any(token in text for token in ("weak", "poor", "mismatch")):
        return 0.2
    if text == "no" or "no match" in text or "reject" in text:
        return 0.0
    match = _NUMERIC_SCORE_RE.search(text)
    if match:
        return max(0.0, min(1.0, float(match.group(0))))
    return 0.5


def judge_clip_temporal(
    clip: ReactionClip,
    *,
    query: str,
    media_ref: str | None = None,
    rubrics: Sequence[VisualRubric] = (),
    store: Any = None,
    backend: VideoBackendDescriptor | None = None,
    offline: bool = False,
    transport: Any = None,
    runner: Any = None,
) -> TemporalJudgment:
    """Evaluate a reaction clip temporally using a video-capable judge backend."""
    _assert_ai_infer_allowed(clip, store)

    resolved_backend = backend or default_openrouter_video_backend()
    assert_video_capable_backend(resolved_backend)

    api_key_env = resolved_backend.api_key_env
    missing_key = (
        transport is None
        and runner is None
        and bool(api_key_env)
        and not os.environ.get(api_key_env)
    )
    if offline or missing_key:
        reason = "offline mode" if offline else f"missing {api_key_env}"
        return TemporalJudgment(
            clip_id=clip.clip_id,
            score=0.5,
            verdict="offline_fallback",
            mode="offline_fallback",
            backend_name=resolved_backend.name,
            model=resolved_backend.model,
            reason=reason,
        )

    prompt = _build_temporal_prompt(clip, query, rubrics)
    try:
        result = evaluate_video_judge(
            resolved_backend,
            media_ref or clip.url_or_path,
            prompt,
            offline=offline,
            transport=transport,
            runner=runner,
        )
    except RuntimeError as exc:
        return TemporalJudgment(
            clip_id=clip.clip_id,
            score=0.5,
            verdict="error_fallback",
            mode="error_fallback",
            backend_name=resolved_backend.name,
            model=resolved_backend.model,
            reason=str(exc),
        )
    if result.status != "ok":
        return TemporalJudgment(
            clip_id=clip.clip_id,
            score=0.5,
            verdict=result.verdict or "unavailable",
            mode=result.status,
            backend_name=result.backend_name,
            model=result.model,
            reason=result.reason,
        )
    return TemporalJudgment(
        clip_id=clip.clip_id,
        score=_verdict_to_score(result.verdict),
        verdict=result.verdict,
        mode="live",
        backend_name=result.backend_name,
        model=result.model,
        reason=result.reason,
    )


__all__ = [
    "TemporalJudgment",
    "default_openrouter_video_backend",
    "judge_clip_temporal",
    "needs_temporal_judge",
]
