"""Tests for visual vibe-match vector extraction, similarity, and GIPHY isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from jif.stores.base import ReactionClip, StorePermissionError, StorePermissions
from jif.vision.vibe_match import (
    cosine_similarity,
    extract_vibe_vector,
    find_similar_vibes,
)


def _make_high_motion_dark_blue_gif(path: Path, *, offset: int = 0) -> Path:
    """Create a dark-blue animated GIF with high frame-to-frame motion."""
    frames: list[Image.Image] = []
    for i in range(4):
        img = Image.new("RGB", (64, 64), (10, 15, 65))
        draw = ImageDraw.Draw(img)
        if (i + offset) % 2 == 0:
            draw.rectangle([0, 0, 32, 64], fill=(40, 80, 210))
        else:
            draw.rectangle([32, 0, 64, 64], fill=(5, 10, 40))
            draw.rectangle([16, 16, 48, 48], fill=(70, 110, 240))
        frames.append(img)
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


def _make_static_bright_yellow_gif(path: Path) -> Path:
    """Create a bright-yellow static animated GIF with zero motion."""
    frames = [Image.new("RGB", (64, 64), (250, 240, 120)) for _ in range(4)]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


class _DummyStore:
    def __init__(self, store_id: str, can_ai_infer: bool) -> None:
        self.store_id = store_id
        self.permissions = StorePermissions(
            can_index=True,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=can_ai_infer,
            requires_attribution=False,
            privacy_class="local_only",
        )


def test_cosine_similarity_edge_cases() -> None:
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0
    assert cosine_similarity([1.0, 2.0], [0.0, 0.0]) == 0.0
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)

    with pytest.raises(ValueError, match="length mismatch"):
        cosine_similarity([1.0, 2.0], [1.0])


def test_extract_vibe_vector_dimension_and_normalization(tmp_path: Path) -> None:
    gif = _make_high_motion_dark_blue_gif(tmp_path / "dark_blue.gif")
    clip = ReactionClip(
        clip_id="db1",
        store_id="local",
        title="Dark Blue Motion",
        url_or_path=str(gif),
    )

    vec = extract_vibe_vector(clip)
    assert vec.clip_id == "db1"
    assert len(vec.values) == 18
    norm_sq = sum(v * v for v in vec.values)
    assert norm_sq == pytest.approx(1.0, abs=1e-6)
    assert set(vec.summary.keys()) == {
        "motion_energy",
        "peak_beat_ratio",
        "loop_seam_delta",
        "mean_luma",
        "contrast",
        "edge_text_density",
    }


def test_find_similar_vibes_ranks_matching_vibe_first(tmp_path: Path) -> None:
    seed_gif = _make_high_motion_dark_blue_gif(tmp_path / "seed_blue.gif", offset=0)
    match_gif = _make_high_motion_dark_blue_gif(tmp_path / "match_blue.gif", offset=1)
    yellow_gif = _make_static_bright_yellow_gif(tmp_path / "static_yellow.gif")

    seed = ReactionClip(
        clip_id="seed",
        store_id="local",
        title="Seed Dark Blue",
        url_or_path=str(seed_gif),
    )
    match = ReactionClip(
        clip_id="match_blue",
        store_id="local",
        title="Match Dark Blue",
        url_or_path=str(match_gif),
    )
    mismatch = ReactionClip(
        clip_id="static_yellow",
        store_id="local",
        title="Static Bright Yellow",
        url_or_path=str(yellow_gif),
    )

    results = find_similar_vibes(seed, [seed, mismatch, match], top_k=5)
    assert [m.clip.clip_id for m in results] == ["match_blue", "static_yellow"]
    assert results[0].similarity > results[1].similarity
    assert "matching color palette" in results[0].shared_traits
    assert "similar motion energy" in results[0].shared_traits
    assert "matching dark mood" in results[0].shared_traits


def test_giphy_and_disallowed_clips_fail_closed(tmp_path: Path) -> None:
    gif = _make_high_motion_dark_blue_gif(tmp_path / "ok.gif")
    ok_clip = ReactionClip(
        clip_id="ok",
        store_id="local",
        title="Local OK",
        url_or_path=str(gif),
    )
    giphy_clip = ReactionClip(
        clip_id="g1",
        store_id="giphy_api",
        title="GIPHY Clip",
        url_or_path=str(tmp_path / "missing.gif"),
    )
    no_ai_clip = ReactionClip(
        clip_id="no_ai",
        store_id="local",
        title="No AI",
        url_or_path=str(tmp_path / "missing.gif"),
        metadata={"can_ai_infer": False},
    )

    with pytest.raises(StorePermissionError):
        extract_vibe_vector(giphy_clip)

    with pytest.raises(StorePermissionError):
        find_similar_vibes(giphy_clip, [ok_clip])

    with pytest.raises(StorePermissionError):
        find_similar_vibes(ok_clip, [giphy_clip])

    with pytest.raises(StorePermissionError):
        extract_vibe_vector(no_ai_clip)

    denied_store = _DummyStore("local", can_ai_infer=False)
    with pytest.raises(StorePermissionError):
        extract_vibe_vector(ok_clip, store=denied_store)
