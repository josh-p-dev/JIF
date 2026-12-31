"""Hosted Jev S1 still-image gate wrapper with fail-closed GIPHY isolation."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from smartscript_depot.multimodal.still_gate import (
    ContactStripMeta,
    StillGateResult,
    StillQuestion,
    evaluate_still_gate,
)

from jif.contracts import VisualRubric
from jif.stores.base import ReactionClip, StorePermissionError, assert_store_allows

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def assert_clip_ai_allowed(clip: ReactionClip, store: Any = None) -> None:
    """Fail closed unless AI inference is explicitly permitted for this clip and store."""
    if store is not None:
        assert_store_allows(store, "can_ai_infer")
    if clip.store_id.lower().startswith("giphy"):
        raise StorePermissionError(
            f"Clip {clip.clip_id!r} belongs to GIPHY store {clip.store_id!r}; "
            "AI inference is forbidden"
        )
    if clip.metadata.get("can_ai_infer") is False:
        raise StorePermissionError(
            f"Clip {clip.clip_id!r} declares can_ai_infer=False; AI inference is forbidden"
        )


def rubrics_to_still_questions(rubrics: Sequence[VisualRubric]) -> list[StillQuestion]:
    """Convert JIF ``VisualRubric`` objects into ``smartscript_depot`` ``StillQuestion`` specs."""
    return [
        StillQuestion(
            id=rubric.facet,
            primitive="choice" if rubric.levels else "score",
            instruction=rubric.question,
            options=list(rubric.levels) if rubric.levels else None,
        )
        for rubric in rubrics
    ]


@dataclass(frozen=True)
class StillGateScore:
    """Normalized evaluation result for a single reaction clip."""

    clip_id: str
    score: float
    mode: str
    rubric_scores: dict[str, float]
    answers: dict[str, Any]
    jev_call_id: str | None = None
    reason: str | None = None


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1}


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _score_metadata_only(
    clip: ReactionClip,
    rubrics: Sequence[VisualRubric],
    query_text: str,
    *,
    mode: str = "metadata_only",
    reason: str | None = None,
) -> StillGateScore:
    clip_tokens = _tokenize(" ".join((clip.title, clip.description, " ".join(clip.tags))))
    query_tokens = _tokenize(query_text)

    rubric_scores: dict[str, float] = {}
    for rubric in rubrics:
        ref_tokens = _tokenize(" ".join((rubric.facet, rubric.question, " ".join(rubric.levels))))
        ref_tokens.update(query_tokens)
        if not ref_tokens:
            rubric_scores[rubric.facet] = 0.0
            continue
        overlap = len(clip_tokens & ref_tokens)
        rubric_scores[rubric.facet] = _clamp01(overlap / len(ref_tokens))

    if rubric_scores:
        mean_score = sum(rubric_scores.values()) / len(rubric_scores)
    elif query_tokens:
        mean_score = _clamp01(len(clip_tokens & query_tokens) / len(query_tokens))
    else:
        mean_score = 0.0

    return StillGateScore(
        clip_id=clip.clip_id,
        score=_clamp01(mean_score),
        mode=mode,
        rubric_scores=rubric_scores,
        answers={},
        jev_call_id=None,
        reason=reason,
    )


def _normalize_answer_score(answer: Any, rubric: VisualRubric | None = None) -> float:
    if isinstance(answer, bool):
        return 1.0 if answer else 0.0
    if isinstance(answer, (int, float)):
        val = float(answer)
        if val > 1.0:
            return _clamp01(val / 100.0)
        return _clamp01(val)
    if isinstance(answer, dict):
        if "score" in answer and isinstance(answer["score"], (int, float)):
            return _normalize_answer_score(answer["score"], rubric)
        probs = answer.get("probabilities") or answer.get("probs")
        if isinstance(probs, dict) and probs:
            if rubric is not None and rubric.levels:
                n = len(rubric.levels)
                if n <= 1:
                    first = rubric.levels[0]
                    val = probs.get(first)
                    if isinstance(val, (int, float)):
                        return _clamp01(val)
                else:
                    weighted = 0.0
                    total = 0.0
                    for idx, level in enumerate(rubric.levels):
                        p = probs.get(level)
                        if isinstance(p, (int, float)):
                            weighted += float(p) * (idx / (n - 1))
                            total += float(p)
                    if total > 0.0:
                        return _clamp01(weighted / total)
            numeric = [float(v) for v in probs.values() if isinstance(v, (int, float))]
            if numeric:
                return _clamp01(max(numeric))
        for key in ("confidence", "value", "probability"):
            if key in answer and isinstance(answer[key], (int, float)):
                return _clamp01(answer[key])
        if "answer" in answer:
            return _normalize_answer_score(answer["answer"], rubric)
    if isinstance(answer, str) and rubric is not None and rubric.levels:
        if answer in rubric.levels:
            if len(rubric.levels) == 1:
                return 1.0
            return _clamp01(rubric.levels.index(answer) / (len(rubric.levels) - 1))
    return 0.0


def score_clip_still_gate(
    clip: ReactionClip,
    rubrics: Sequence[VisualRubric],
    *,
    image_bytes: bytes | None = None,
    contact_strip: ContactStripMeta | None = None,
    mime_type: str = "image/png",
    store: Any = None,
    offline: bool = False,
    query_text: str = "",
    transport: Any = None,
) -> StillGateScore:
    """Evaluate a reaction clip via hosted Jev S1 still gate or deterministic metadata fallback."""
    assert_clip_ai_allowed(clip, store=store)

    has_key = bool(os.environ.get("JEV_API_KEY"))
    if offline or image_bytes is None or (transport is None and not has_key):
        if offline:
            reason = "offline"
        elif image_bytes is None:
            reason = "no_image_bytes"
        else:
            reason = "missing_jev_api_key"
        return _score_metadata_only(
            clip,
            rubrics,
            query_text,
            mode="metadata_only",
            reason=reason,
        )

    questions = rubrics_to_still_questions(rubrics)
    context = query_text.strip() or None
    result: StillGateResult = evaluate_still_gate(
        image_bytes,
        questions,
        mime_type=mime_type,
        contact_strip=contact_strip,
        context=context,
        offline=False,
        model="jev-1.16.0",
        transport=transport,
    )

    if result.status == "INTELLIGENCE_UNAVAILABLE":
        return _score_metadata_only(
            clip,
            rubrics,
            query_text,
            mode="metadata_only_fallback",
            reason=result.reason or "INTELLIGENCE_UNAVAILABLE",
        )

    rubric_by_facet = {r.facet: r for r in rubrics}
    rubric_scores: dict[str, float] = {}
    for rubric in rubrics:
        raw_answer = result.answers.get(rubric.facet)
        rubric_scores[rubric.facet] = _normalize_answer_score(
            raw_answer, rubric_by_facet.get(rubric.facet)
        )

    mean_score = (
        sum(rubric_scores.values()) / len(rubric_scores) if rubric_scores else 0.0
    )

    return StillGateScore(
        clip_id=clip.clip_id,
        score=_clamp01(mean_score),
        mode="jev_still_gate",
        rubric_scores=rubric_scores,
        answers=dict(result.answers),
        jev_call_id=result.jev_call_id,
        reason=result.reason,
    )
