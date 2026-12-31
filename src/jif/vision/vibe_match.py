"""Visual vibe-match using normalized RGB color bins and motion fingerprints.

Fail-closed: every clip processed by this module is gated through
``assert_clip_ai_allowed`` so GIPHY and ``can_ai_infer=False`` clips are never
read or analyzed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from jif.stores.base import ReactionClip
from jif.vision.contact_strip import extract_animation_frames
from jif.vision.preindex import compute_visual_fingerprint
from jif.vision.still_gate import assert_clip_ai_allowed

_COLOR_BINS_PER_CHANNEL = 4
_BIN_WIDTH = 256 // _COLOR_BINS_PER_CHANNEL  # 64
_MOTION_SCALE = 80.0
_LOOP_SEAM_SCALE = 80.0
_LUMA_SCALE = 255.0
_CONTRAST_SCALE = 90.0
_EDGE_TEXT_SCALE = 0.25


@dataclass(frozen=True)
class VibeVector:
    """Normalized 18-dimensional visual vibe vector for a single reaction clip."""

    clip_id: str
    values: tuple[float, ...]
    summary: dict[str, float]


@dataclass(frozen=True)
class VibeMatch:
    """Ranked vibe-similarity match for a candidate reaction clip."""

    clip: ReactionClip
    similarity: float
    shared_traits: tuple[str, ...]


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _compute_rgb_bins(frames: Sequence[tuple[Image.Image, int]]) -> list[float]:
    """Compute normalized 12-dim RGB histogram (4 bins per channel) across frames."""
    counts = [0] * (_COLOR_BINS_PER_CHANNEL * 3)
    total_pixels = 0
    for img, _ in frames:
        rgb = img.convert("RGB")
        # Downsample large frames to keep extraction fast and deterministic
        thumb = rgb.copy()
        thumb.thumbnail((64, 64))
        hist = thumb.histogram()  # 768 entries: 256 R, 256 G, 256 B
        for ch in range(3):
            base = ch * 256
            out_base = ch * _COLOR_BINS_PER_CHANNEL
            for b in range(_COLOR_BINS_PER_CHANNEL):
                start = base + b * _BIN_WIDTH
                counts[out_base + b] += sum(hist[start : start + _BIN_WIDTH])
        total_pixels += thumb.width * thumb.height

    if total_pixels <= 0:
        return [0.0] * (_COLOR_BINS_PER_CHANNEL * 3)
    return [c / total_pixels for c in counts]


def _l2_normalize(vec: Sequence[float]) -> tuple[float, ...]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return tuple(0.0 for _ in vec)
    return tuple(v / norm for v in vec)


def extract_vibe_vector(
    clip: ReactionClip,
    *,
    store: Any = None,
) -> VibeVector:
    """Extract a normalized 18-dim ``VibeVector`` for ``clip``.

    Combines compact RGB color bins (12 dims: 4 bins per channel) with
    ``compute_visual_fingerprint`` dynamics (6 dims: ``motion_energy``,
    ``peak_beat_ratio``, ``loop_seam_delta``, ``mean_luma``, ``contrast``,
    ``edge_text_density``).

    Fail-closed: raises ``StorePermissionError`` if AI inference is forbidden.
    """
    assert_clip_ai_allowed(clip, store=store)

    file_path = Path(clip.url_or_path)
    frames = extract_animation_frames(file_path)
    if not frames:
        raise ValueError(f"Source image contains no decodable frames: {file_path}")

    color_bins = _compute_rgb_bins(frames)
    fp = compute_visual_fingerprint(file_path)

    motion_norm = _clamp01(fp.motion_energy / _MOTION_SCALE)
    peak_beat_ratio = _clamp01(fp.peak_beat_ms / max(1, fp.duration_ms))
    loop_seam_norm = _clamp01(fp.loop_seam_delta / _LOOP_SEAM_SCALE)
    mean_luma_norm = _clamp01(fp.mean_luma / _LUMA_SCALE)
    contrast_norm = _clamp01(fp.contrast / _CONTRAST_SCALE)
    edge_text_norm = _clamp01(fp.edge_text_density / _EDGE_TEXT_SCALE)

    dynamics = [
        motion_norm,
        peak_beat_ratio,
        loop_seam_norm,
        mean_luma_norm,
        contrast_norm,
        edge_text_norm,
    ]
    raw_values = color_bins + dynamics
    values = _l2_normalize(raw_values)

    summary: dict[str, float] = {
        "motion_energy": round(motion_norm, 4),
        "peak_beat_ratio": round(peak_beat_ratio, 4),
        "loop_seam_delta": round(loop_seam_norm, 4),
        "mean_luma": round(mean_luma_norm, 4),
        "contrast": round(contrast_norm, 4),
        "edge_text_density": round(edge_text_norm, 4),
    }

    return VibeVector(
        clip_id=clip.clip_id,
        values=values,
        summary=summary,
    )


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute safe cosine similarity in ``[-1.0, 1.0]``.

    Returns ``0.0`` if either vector has zero norm.
    Raises ``ValueError`` if vector lengths differ.
    """
    if len(a) != len(b):
        raise ValueError(f"Vector length mismatch: {len(a)} != {len(b)}")
    if not a:
        return 0.0

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b, strict=True):
        fx = float(x)
        fy = float(y)
        dot += fx * fy
        norm_a += fx * fx
        norm_b += fy * fy

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    sim = dot / (math.sqrt(norm_a) * math.sqrt(norm_b))
    return max(-1.0, min(1.0, sim))


def _derive_shared_traits(seed: VibeVector, cand: VibeVector) -> tuple[str, ...]:
    """Generate human-readable shared-trait labels between two vibe vectors."""
    traits: list[str] = []

    color_sim = cosine_similarity(seed.values[:12], cand.values[:12])
    if color_sim >= 0.85:
        traits.append("matching color palette")

    motion_diff = abs(seed.summary["motion_energy"] - cand.summary["motion_energy"])
    if motion_diff <= 0.2:
        traits.append("similar motion energy")

    luma_diff = abs(seed.summary["mean_luma"] - cand.summary["mean_luma"])
    if luma_diff <= 0.2:
        if seed.summary["mean_luma"] < 0.4 and cand.summary["mean_luma"] < 0.4:
            traits.append("matching dark mood")
        elif seed.summary["mean_luma"] > 0.6 and cand.summary["mean_luma"] > 0.6:
            traits.append("matching bright mood")
        else:
            traits.append("similar brightness")

    loop_diff = abs(seed.summary["loop_seam_delta"] - cand.summary["loop_seam_delta"])
    if loop_diff <= 0.2:
        traits.append("comparable loop smoothness")

    contrast_diff = abs(seed.summary["contrast"] - cand.summary["contrast"])
    if contrast_diff <= 0.2:
        traits.append("similar contrast")

    return tuple(traits)


def find_similar_vibes(
    seed_clip: ReactionClip,
    candidates: Sequence[ReactionClip],
    *,
    top_k: int = 5,
    store_by_id: Mapping[str, Any] | None = None,
) -> list[VibeMatch]:
    """Rank ``candidates`` by visual vibe similarity to ``seed_clip``.

    Fail-closed: rejects GIPHY and ``can_ai_infer=False`` clips on both the seed
    and every candidate before reading any pixels.
    Excludes ``seed_clip.clip_id`` from the returned matches.
    """
    stores = store_by_id or {}
    seed_store = stores.get(seed_clip.store_id)
    seed_vec = extract_vibe_vector(seed_clip, store=seed_store)

    matches: list[VibeMatch] = []
    for cand in candidates:
        cand_store = stores.get(cand.store_id)
        if cand.clip_id == seed_clip.clip_id:
            assert_clip_ai_allowed(cand, store=cand_store)
            continue
        cand_vec = extract_vibe_vector(cand, store=cand_store)
        sim = cosine_similarity(seed_vec.values, cand_vec.values)
        traits = _derive_shared_traits(seed_vec, cand_vec)
        matches.append(VibeMatch(clip=cand, similarity=sim, shared_traits=traits))

    matches.sort(key=lambda m: (-m.similarity, m.clip.clip_id))
    return matches[: max(0, top_k)]
