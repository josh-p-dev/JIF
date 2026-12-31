"""Tests for src/jif/vision/contact_strip.py."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw
from smartscript_depot.multimodal.still_gate import (
    MAX_STILL_DIM,
    MIN_STILL_DIM,
    validate_still_image,
)

from jif.vision.contact_strip import (
    build_contact_strip,
    extract_animation_frames,
    select_keyframe_indices,
)


def _make_animated_bytes(
    frames: list[Image.Image],
    *,
    fmt: str = "GIF",
    duration_ms: int = 120,
) -> bytes:
    buf = io.BytesIO()
    frames[0].save(
        buf,
        format=fmt,
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
    )
    return buf.getvalue()


def _make_color_frames_with_peak(size: tuple[int, int] = (160, 120)) -> list[Image.Image]:
    """Create 8 frames where frame 2 has a dramatic full-frame color/shape jump."""
    frames: list[Image.Image] = []
    for i in range(8):
        if i == 2:
            img = Image.new("RGB", size, (255, 255, 0))
            draw = ImageDraw.Draw(img)
            draw.rectangle((10, 10, size[0] - 10, size[1] - 10), fill=(255, 0, 255))
        else:
            img = Image.new("RGB", size, (10, 20, 40 + i * 2))
        frames.append(img)
    return frames


def test_animated_gif_contact_strip_and_peak_selection() -> None:
    frames = _make_color_frames_with_peak((160, 120))
    gif_bytes = _make_animated_bytes(frames, fmt="GIF", duration_ms=100)

    artifact = build_contact_strip(gif_bytes, max_frames=5, source_media_id="gif-001")
    assert MIN_STILL_DIM <= artifact.width <= MAX_STILL_DIM
    assert MIN_STILL_DIM <= artifact.height <= MAX_STILL_DIM
    assert artifact.mime_type == "image/png"
    assert artifact.meta.source_media_id == "gif-001"
    assert artifact.meta.frame_count == len(artifact.frame_indices)
    assert artifact.meta.timestamps_ms == sorted(artifact.meta.timestamps_ms)
    assert all(b > a for a, b in zip(artifact.meta.timestamps_ms, artifact.meta.timestamps_ms[1:]))
    assert 0 in artifact.frame_indices
    assert 7 in artifact.frame_indices
    assert 2 in artifact.frame_indices

    meta = validate_still_image(artifact.image_bytes, artifact.mime_type)
    assert meta.width == artifact.width
    assert meta.height == artifact.height


def test_animated_webp_from_path(tmp_path: Path) -> None:
    frames = _make_color_frames_with_peak((180, 120))
    webp_path = tmp_path / "sample.webp"
    frames[0].save(
        webp_path,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=150,
        loop=0,
        lossless=True,
    )

    extracted = extract_animation_frames(webp_path)
    assert len(extracted) == len(frames)

    indices = select_keyframe_indices(extracted, max_frames=5)
    assert 2 in indices

    artifact = build_contact_strip(webp_path, max_frames=5, output_format="JPEG")
    assert artifact.mime_type == "image/jpeg"
    assert MIN_STILL_DIM <= artifact.width <= MAX_STILL_DIM
    assert MIN_STILL_DIM <= artifact.height <= MAX_STILL_DIM
    assert artifact.meta.timestamps_ms == sorted(artifact.meta.timestamps_ms)
    validate_still_image(artifact.image_bytes, artifact.mime_type)


def test_tiny_gif_upscaled_to_still_gate_bounds() -> None:
    frames = [Image.new("RGB", (64, 64), (i * 40, 100, 150)) for i in range(4)]
    gif_bytes = _make_animated_bytes(frames, fmt="GIF", duration_ms=80)

    artifact = build_contact_strip(gif_bytes, max_frames=4)
    assert MIN_STILL_DIM <= artifact.width <= MAX_STILL_DIM
    assert MIN_STILL_DIM <= artifact.height <= MAX_STILL_DIM
    validate_still_image(artifact.image_bytes, artifact.mime_type)


def test_wide_gif_clamped_to_still_gate_bounds() -> None:
    frames = [Image.new("RGB", (1200, 400), (20, i * 50, 200)) for i in range(5)]
    gif_bytes = _make_animated_bytes(frames, fmt="GIF", duration_ms=90)

    artifact = build_contact_strip(gif_bytes, max_frames=5)
    assert MIN_STILL_DIM <= artifact.width <= MAX_STILL_DIM
    assert MIN_STILL_DIM <= artifact.height <= MAX_STILL_DIM
    validate_still_image(artifact.image_bytes, artifact.mime_type)


def test_single_frame_static_gif() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (100, 80), (200, 50, 50)).save(buf, format="GIF")

    artifact = build_contact_strip(buf.getvalue(), max_frames=5)
    assert artifact.frame_indices == (0,)
    assert artifact.meta.frame_count == 1
    assert artifact.meta.timestamps_ms == [0]
    assert MIN_STILL_DIM <= artifact.width <= MAX_STILL_DIM
    assert MIN_STILL_DIM <= artifact.height <= MAX_STILL_DIM
    validate_still_image(artifact.image_bytes, artifact.mime_type)
