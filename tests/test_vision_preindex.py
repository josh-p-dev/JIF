"""Tests for local visual pre-indexer and SHA-256 fingerprint cache."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from jif.stores.base import ReactionClip, StorePermissionError, StorePermissions
from jif.vision.preindex import (
    VisualFingerprint,
    VisualPreIndexer,
    compute_visual_fingerprint,
)


def _make_static_gif(path: Path, size: tuple[int, int] = (64, 64)) -> Path:
    frames = [Image.new("RGB", size, (100, 120, 140)) for _ in range(3)]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


def _make_high_motion_gif(path: Path, size: tuple[int, int] = (64, 64)) -> Path:
    colors = [(0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0)]
    frames = [Image.new("RGB", size, c) for c in colors]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


def _make_text_band_gif(path: Path, size: tuple[int, int] = (128, 64)) -> Path:
    frames: list[Image.Image] = []
    for _ in range(2):
        img = Image.new("RGB", size, (20, 20, 20))
        draw = ImageDraw.Draw(img)
        for x in range(4, size[0] - 4, 6):
            draw.line([(x, 12), (x, size[1] - 12)], fill=(255, 255, 255), width=2)
        for y in range(12, size[1] - 12, 8):
            draw.line([(4, y), (size[0] - 4, y)], fill=(255, 255, 255), width=1)
        frames.append(img)
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return path


def test_compute_visual_fingerprint_static_vs_high_motion_vs_text_band(tmp_path: Path) -> None:
    static_fp = compute_visual_fingerprint(_make_static_gif(tmp_path / "static.gif"))
    motion_fp = compute_visual_fingerprint(_make_high_motion_gif(tmp_path / "motion.gif"))
    text_fp = compute_visual_fingerprint(_make_text_band_gif(tmp_path / "text.gif"))

    assert isinstance(static_fp, VisualFingerprint)
    assert static_fp.frame_count >= 1
    assert static_fp.motion_energy == 0.0
    assert static_fp.loop_seam_delta == 0.0

    assert motion_fp.frame_count == 4
    assert motion_fp.motion_energy > static_fp.motion_energy
    assert motion_fp.loop_seam_delta > 0.0

    assert text_fp.edge_text_density > static_fp.edge_text_density
    assert text_fp.cached_facets["text_overlay"] > static_fp.cached_facets["text_overlay"]


def test_preindex_clip_cache_hit_on_second_run(tmp_path: Path) -> None:
    gif_path = _make_high_motion_gif(tmp_path / "clip.gif")
    clip = ReactionClip(
        clip_id="local-clip-1",
        store_id="local",
        title="Clip One",
        url_or_path=str(gif_path),
        metadata={"can_ai_infer": True},
    )
    indexer = VisualPreIndexer(":memory:")
    try:
        fp1, hit1 = indexer.preindex_clip(clip)
        fp2, hit2 = indexer.preindex_clip(clip)
        assert hit1 is False
        assert hit2 is True
        assert fp1 == fp2
        assert indexer.get(fp1.sha256) == fp1
    finally:
        indexer.close()


def test_preindex_clip_fails_closed_on_giphy(tmp_path: Path) -> None:
    gif_path = _make_static_gif(tmp_path / "giphy.gif")
    clip = ReactionClip(
        clip_id="giphy-123",
        store_id="giphy",
        title="GIPHY Clip",
        url_or_path=str(gif_path),
        metadata={"can_ai_infer": True},
    )
    indexer = VisualPreIndexer(":memory:")
    try:
        with pytest.raises(StorePermissionError):
            indexer.preindex_clip(clip)
    finally:
        indexer.close()


def test_preindex_clip_fails_closed_on_store_permission(tmp_path: Path) -> None:
    gif_path = _make_static_gif(tmp_path / "restricted.gif")
    clip = ReactionClip(
        clip_id="local-restricted",
        store_id="custom",
        title="Restricted Clip",
        url_or_path=str(gif_path),
        metadata={"can_ai_infer": True},
    )

    class _NoAIStore:
        store_id = "custom"
        permissions = StorePermissions(
            can_index=True,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=False,
            requires_attribution=False,
            privacy_class="local",
        )

    indexer = VisualPreIndexer(":memory:")
    try:
        with pytest.raises(StorePermissionError):
            indexer.preindex_clip(clip, store=_NoAIStore())
    finally:
        indexer.close()


def test_preindex_folder_stats_and_second_pass_cache_hits(tmp_path: Path) -> None:
    _make_static_gif(tmp_path / "a_static.gif")
    _make_high_motion_gif(tmp_path / "b_motion.gif")

    indexer = VisualPreIndexer(":memory:")
    try:
        stats1 = indexer.preindex_folder(tmp_path)
        assert stats1 == {"fingerprinted": 2, "cached_hits": 0, "skipped": 0}

        stats2 = indexer.preindex_folder(tmp_path)
        assert stats2 == {"fingerprinted": 0, "cached_hits": 2, "skipped": 0}
    finally:
        indexer.close()


def test_score_from_cache_adjustments(tmp_path: Path) -> None:
    static_fp = compute_visual_fingerprint(_make_static_gif(tmp_path / "static.gif"))
    motion_fp = compute_visual_fingerprint(_make_high_motion_gif(tmp_path / "motion.gif"))

    indexer = VisualPreIndexer(":memory:")
    try:
        indexer.put(static_fp)
        indexer.put(motion_fp)

        assert indexer.score_from_cache("missing-sha", prefer=("motion",)) == 0.0
        assert indexer.score_from_cache(
            motion_fp.sha256, prefer=("motion",)
        ) > indexer.score_from_cache(static_fp.sha256, prefer=("motion",))
        assert indexer.score_from_cache(
            motion_fp.sha256, avoid=("motion",)
        ) < indexer.score_from_cache(static_fp.sha256, avoid=("motion",))
    finally:
        indexer.close()
