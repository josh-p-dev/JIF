"""Tests for pure-Pillow GIF Loop-Doctor forge."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageSequence

from jif.forge import ForgeOptions, ForgeResult, forge_gif


def _make_gif(
    path: Path,
    colors: list[tuple[int, int, int]],
    size: tuple[int, int] = (80, 60),
    durations: list[int] | int = 100,
) -> Path:
    frames: list[Image.Image] = []
    for idx, color in enumerate(colors):
        img = Image.new("RGB", size, color)
        draw = ImageDraw.Draw(img)
        draw.rectangle([idx * 4, 4, idx * 4 + 12, 16], fill=(255 - color[0], color[1], 200))
        frames.append(img)
    frames[0].save(
        path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
    )
    return path


def _read_durations(path: Path) -> list[int]:
    with Image.open(path) as im:
        return [int(frame.info.get("duration") or 0) for frame in ImageSequence.Iterator(im)]


def _read_first_frame(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB").copy()


def test_basic_forge_roundtrip(tmp_path: Path) -> None:
    src = _make_gif(
        tmp_path / "in.gif",
        [(20, 40, 80), (40, 80, 120), (60, 120, 160), (80, 160, 200)],
        size=(64, 48),
        durations=100,
    )
    dst = tmp_path / "nested" / "out.gif"
    result = forge_gif(src, dst)

    assert isinstance(result, ForgeResult)
    assert result.output_path == dst
    assert dst.exists()
    assert result.input_bytes == src.stat().st_size
    assert result.output_bytes == dst.stat().st_size
    assert result.frame_count == 4
    assert result.duration_ms == 400
    assert result.width == 64
    assert result.height == 48
    assert result.operations_applied == ()


def test_trim_start_and_end_ms(tmp_path: Path) -> None:
    src = _make_gif(
        tmp_path / "in.gif",
        [(i * 40, 30, 30) for i in range(6)],
        durations=100,
    )
    dst = tmp_path / "trimmed.gif"
    result = forge_gif(src, dst, ForgeOptions(start_ms=100, end_ms=400))

    assert result.frame_count == 3
    assert result.duration_ms == 300
    assert "trim" in result.operations_applied


def test_auto_peak_window_centers_around_spike(tmp_path: Path) -> None:
    # Subtle frames except a dramatic white flash spike at frame 5.
    colors = [
        (10, 10, 10),
        (12, 12, 12),
        (14, 14, 14),
        (16, 16, 16),
        (18, 18, 18),
        (250, 250, 250),
        (248, 248, 248),
        (246, 246, 246),
        (244, 244, 244),
        (242, 242, 242),
    ]
    src = _make_gif(tmp_path / "spike.gif", colors, durations=100)
    dst = tmp_path / "peak.gif"
    result = forge_gif(src, dst, ForgeOptions(auto_peak_window_ms=300))

    assert result.frame_count == 3
    assert "auto_peak_window" in result.operations_applied
    # Peak window should contain the bright spike frame, not just the dark opening.
    with Image.open(dst) as im:
        luminances = [
            sum(frame.convert("L").getdata()) / (frame.size[0] * frame.size[1])
            for frame in ImageSequence.Iterator(im)
        ]
    assert max(luminances) > 200


def test_speed_factor_slower_and_faster_with_clamp(tmp_path: Path) -> None:
    src = _make_gif(
        tmp_path / "in.gif",
        [(20, 20, 20), (80, 80, 80), (140, 140, 140)],
        durations=30,
    )
    slow_dst = tmp_path / "slow.gif"
    slow_res = forge_gif(src, slow_dst, ForgeOptions(speed_factor=0.5))
    assert _read_durations(slow_dst) == [60, 60, 60]
    assert slow_res.duration_ms == 180
    assert "speed" in slow_res.operations_applied

    fast_dst = tmp_path / "fast.gif"
    fast_res = forge_gif(src, fast_dst, ForgeOptions(speed_factor=2.0))
    # 30 / 2.0 = 15ms, clamped to >= 20ms.
    assert _read_durations(fast_dst) == [20, 20, 20]
    assert fast_res.duration_ms == 60
    assert "speed" in fast_res.operations_applied

    with pytest.raises(ValueError, match="speed_factor"):
        forge_gif(src, tmp_path / "bad.gif", ForgeOptions(speed_factor=0.0))


def test_boomerang_frame_count(tmp_path: Path) -> None:
    src = _make_gif(
        tmp_path / "in.gif",
        [(10, 0, 0), (60, 0, 0), (120, 0, 0), (180, 0, 0)],
        durations=100,
    )
    dst = tmp_path / "boom.gif"
    result = forge_gif(src, dst, ForgeOptions(boomerang=True))

    # n=4 -> n + (n - 2) = 6 frames.
    assert result.frame_count == 6
    assert result.duration_ms == 600
    assert "boomerang" in result.operations_applied


def test_captions_change_pixels(tmp_path: Path) -> None:
    src = _make_gif(
        tmp_path / "in.gif",
        [(30, 60, 90), (50, 80, 110)],
        size=(120, 80),
        durations=100,
    )
    plain_dst = tmp_path / "plain.gif"
    cap_dst = tmp_path / "captioned.gif"

    forge_gif(src, plain_dst, ForgeOptions())
    cap_res = forge_gif(
        src,
        cap_dst,
        ForgeOptions(top_caption="TOP", bottom_caption="BOTTOM"),
    )

    assert "caption" in cap_res.operations_applied
    diff = ImageChops.difference(_read_first_frame(plain_dst), _read_first_frame(cap_dst))
    assert any(sum(px) > 0 for px in diff.getdata())


def test_max_bytes_budget_compliance(tmp_path: Path) -> None:
    # Build a noisy multi-frame GIF that is fairly large before optimization.
    frames: list[Image.Image] = []
    for i in range(6):
        img = Image.new("RGB", (160, 120))
        pixels = img.load()
        assert pixels is not None
        for y in range(120):
            for x in range(160):
                pixels[x, y] = ((x * 7 + i * 31) % 256, (y * 11 + i * 17) % 256, (x + y * 3) % 256)
        frames.append(img)
    src = tmp_path / "noisy.gif"
    frames[0].save(
        src,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )

    budget = max(4096, src.stat().st_size // 4)
    dst = tmp_path / "small.gif"
    result = forge_gif(src, dst, ForgeOptions(max_bytes=budget))

    assert result.output_bytes <= budget
    assert dst.stat().st_size == result.output_bytes
    assert "max_bytes_optimize" in result.operations_applied
