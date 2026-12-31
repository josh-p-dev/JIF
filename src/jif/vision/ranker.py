"""Fail-closed vision-grounded ranker fusing recall, still gate, temporal judge, and local boost."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jif.contracts import ContextSlice, SearchPlan
from jif.stores.base import ReactionClip
from jif.vision.contact_strip import ContactStripArtifact, build_contact_strip
from jif.vision.still_gate import (
    StillGateScore,
    assert_clip_ai_allowed,
    score_clip_still_gate,
)
from jif.vision.video_judge import (
    TemporalJudgment,
    judge_clip_temporal,
    needs_temporal_judge,
)

_ANIMATED_SUFFIXES = frozenset({".gif", ".webp"})
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1}


@dataclass(frozen=True)
class ClipProvenance:
    """Explainable scoring provenance attached to each ranked clip."""

    scoring_mode: str
    base_recall_score: float
    still_gate_score: float | None
    rubric_scores: dict[str, float]
    temporal_score: float | None
    temporal_verdict: str | None
    local_boost: float
    final_score: float
    license: str | None
    attribution: str | None
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize provenance into a plain JSON-safe dictionary."""
        return {
            "scoring_mode": self.scoring_mode,
            "base_recall_score": self.base_recall_score,
            "still_gate_score": self.still_gate_score,
            "rubric_scores": dict(self.rubric_scores),
            "temporal_score": self.temporal_score,
            "temporal_verdict": self.temporal_verdict,
            "local_boost": self.local_boost,
            "final_score": self.final_score,
            "license": self.license,
            "attribution": self.attribution,
            "explanation": self.explanation,
        }


@dataclass(frozen=True)
class RankedClip:
    """A reaction clip paired with its final fused score and provenance."""

    clip: ReactionClip
    score: float
    provenance: ClipProvenance


def _local_animated_path(url_or_path: str) -> Path | None:
    """Return a Path if ``url_or_path`` points to an existing local GIF/WebP file."""
    if not url_or_path or "://" in url_or_path:
        return None
    candidate = Path(url_or_path)
    if candidate.suffix.lower() in _ANIMATED_SUFFIXES and candidate.is_file():
        return candidate
    return None


def _compute_local_boost(
    clip: ReactionClip,
    context_slice: ContextSlice | None,
) -> float:
    """Compute a normalized local personalization boost in [0.0, 1.0].

    Only active when ``context_slice`` carries signals AND explicitly grants
    ``"local_ranking"`` in ``may_influence``.
    """
    if context_slice is None or not context_slice.signals:
        return 0.0
    if "local_ranking" not in context_slice.may_influence:
        return 0.0

    clip_tokens = _tokenize(" ".join((clip.title, clip.description, " ".join(clip.tags))))
    signal_tokens: set[str] = set()
    for signal in context_slice.signals:
        if isinstance(signal.value, str):
            signal_tokens.update(_tokenize(signal.value))
        signal_tokens.update(_tokenize(signal.field))

    if not signal_tokens:
        return 0.0
    overlap = len(clip_tokens & signal_tokens)
    return _clamp01(overlap / len(signal_tokens))


def _build_explanation(
    *,
    scoring_mode: str,
    base_recall_score: float,
    still_gate_score: float | None,
    rubric_scores: Mapping[str, float],
    temporal_score: float | None,
    temporal_verdict: str | None,
    local_boost: float,
    final_score: float,
) -> str:
    """Build a concise human-readable 'Why this?' explanation string."""
    parts = [f"Why this? ({scoring_mode}, score={final_score:.2f})"]
    if still_gate_score is not None:
        parts.append(f"still={still_gate_score:.2f}")
    if rubric_scores:
        best_facet, best_val = max(rubric_scores.items(), key=lambda item: item[1])
        parts.append(f"best rubric {best_facet}={best_val:.2f}")
    if temporal_score is not None:
        verdict_note = f" ({temporal_verdict})" if temporal_verdict else ""
        parts.append(f"temporal={temporal_score:.2f}{verdict_note}")
    parts.append(f"recall={base_recall_score:.2f}")
    if local_boost > 0.0:
        parts.append(f"local_boost=+{local_boost:.2f}")
    return "; ".join(parts)


class VisionRanker:
    """Multi-stage ranker combining recall, still-gate vision, temporal judge, and local boost."""

    def __init__(
        self,
        *,
        still_weight: float = 0.50,
        temporal_weight: float = 0.25,
        recall_weight: float = 0.20,
        local_weight: float = 0.05,
        top_k_temporal: int = 3,
        still_transport: Any = None,
        video_transport: Any = None,
        video_runner: Any = None,
        video_backend: Any = None,
    ) -> None:
        self.still_weight = still_weight
        self.temporal_weight = temporal_weight
        self.recall_weight = recall_weight
        self.local_weight = local_weight
        self.top_k_temporal = max(0, top_k_temporal)
        self.still_transport = still_transport
        self.video_transport = video_transport
        self.video_runner = video_runner
        self.video_backend = video_backend

    def _compute_weighted_score(
        self,
        *,
        still_score: float,
        recall_score: float,
        local_boost: float,
        temporal_score: float | None,
    ) -> float:
        if temporal_score is None:
            total_weight = self.still_weight + self.recall_weight + self.local_weight
            if total_weight <= 0.0:
                return 0.0
            raw = (
                self.still_weight * still_score
                + self.recall_weight * recall_score
                + self.local_weight * local_boost
            ) / total_weight
            return _clamp01(raw)

        total_weight = (
            self.still_weight + self.temporal_weight + self.recall_weight + self.local_weight
        )
        if total_weight <= 0.0:
            return 0.0
        raw = (
            self.still_weight * still_score
            + self.temporal_weight * temporal_score
            + self.recall_weight * recall_score
            + self.local_weight * local_boost
        ) / total_weight
        return _clamp01(raw)

    def rank(
        self,
        clips: Sequence[ReactionClip],
        *,
        plan: SearchPlan,
        query: str = "",
        context_slice: ContextSlice | None = None,
        store_by_id: Mapping[str, Any] | None = None,
        offline: bool = False,
    ) -> list[RankedClip]:
        """Rank AI-inferable clips with fail-closed GIPHY / ``can_ai_infer`` enforcement."""
        if not clips:
            return []

        # Fail-closed S0 fence: validate EVERY clip before touching any frames or vision calls.
        stores = store_by_id or {}
        for clip in clips:
            assert_clip_ai_allowed(clip, store=stores.get(clip.store_id))

        effective_query = query or plan.meaning
        n = len(clips)

        # Stage 1: Recall score + contact-strip extraction + still gate + local boost.
        candidates: list[dict[str, Any]] = []
        for idx, clip in enumerate(clips):
            store = stores.get(clip.store_id)
            base_recall_score = _clamp01(1.0 - (idx / n)) if n > 1 else 1.0

            artifact: ContactStripArtifact | None = None
            local_path = _local_animated_path(clip.url_or_path)
            if not offline and local_path is not None:
                artifact = build_contact_strip(
                    local_path,
                    source_media_id=clip.clip_id,
                )

            still_result: StillGateScore = score_clip_still_gate(
                clip,
                plan.rubrics,
                image_bytes=artifact.image_bytes if artifact is not None else None,
                contact_strip=artifact.meta if artifact is not None else None,
                mime_type=artifact.mime_type if artifact is not None else "image/png",
                store=store,
                offline=offline,
                query_text=effective_query,
                transport=self.still_transport,
            )

            local_boost = _compute_local_boost(clip, context_slice)
            prelim_score = self._compute_weighted_score(
                still_score=still_result.score,
                recall_score=base_recall_score,
                local_boost=local_boost,
                temporal_score=None,
            )
            candidates.append(
                {
                    "idx": idx,
                    "clip": clip,
                    "store": store,
                    "base_recall_score": base_recall_score,
                    "still_result": still_result,
                    "local_boost": local_boost,
                    "prelim_score": prelim_score,
                    "temporal_result": None,
                }
            )

        # Stage 2: Optional temporal judge on top-K finalists only.
        if self.top_k_temporal > 0 and needs_temporal_judge(effective_query, plan.rubrics):
            finalists = sorted(
                candidates,
                key=lambda item: (-item["prelim_score"], item["idx"]),
            )[: self.top_k_temporal]
            for item in finalists:
                clip = item["clip"]
                judgment: TemporalJudgment = judge_clip_temporal(
                    clip,
                    query=effective_query,
                    rubrics=plan.rubrics,
                    store=item["store"],
                    backend=self.video_backend,
                    offline=offline,
                    transport=self.video_transport,
                    runner=self.video_runner,
                )
                item["temporal_result"] = judgment

        # Stage 3: Final fusion, provenance assembly, and stable descending sort.
        ranked_items: list[tuple[float, int, RankedClip]] = []
        for item in candidates:
            clip = item["clip"]
            still_result = item["still_result"]
            temporal_result: TemporalJudgment | None = item["temporal_result"]
            local_boost = item["local_boost"]
            base_recall_score = item["base_recall_score"]

            temporal_score = temporal_result.score if temporal_result is not None else None
            temporal_verdict = temporal_result.verdict if temporal_result is not None else None

            if temporal_result is not None:
                scoring_mode = f"{still_result.mode}+{temporal_result.mode}"
            else:
                scoring_mode = still_result.mode

            final_score = self._compute_weighted_score(
                still_score=still_result.score,
                recall_score=base_recall_score,
                local_boost=local_boost,
                temporal_score=temporal_score,
            )

            explanation = _build_explanation(
                scoring_mode=scoring_mode,
                base_recall_score=base_recall_score,
                still_gate_score=still_result.score,
                rubric_scores=still_result.rubric_scores,
                temporal_score=temporal_score,
                temporal_verdict=temporal_verdict,
                local_boost=local_boost,
                final_score=final_score,
            )

            license_val = clip.metadata.get("license")
            attribution_val = clip.metadata.get("attribution")
            provenance = ClipProvenance(
                scoring_mode=scoring_mode,
                base_recall_score=base_recall_score,
                still_gate_score=still_result.score,
                rubric_scores=dict(still_result.rubric_scores),
                temporal_score=temporal_score,
                temporal_verdict=temporal_verdict,
                local_boost=local_boost,
                final_score=final_score,
                license=str(license_val) if license_val is not None else None,
                attribution=str(attribution_val) if attribution_val is not None else None,
                explanation=explanation,
            )
            ranked_items.append(
                (
                    final_score,
                    item["idx"],
                    RankedClip(clip=clip, score=final_score, provenance=provenance),
                )
            )

        ranked_items.sort(key=lambda entry: (-entry[0], entry[1]))
        return [entry[2] for entry in ranked_items]


__all__ = [
    "ClipProvenance",
    "RankedClip",
    "VisionRanker",
]
