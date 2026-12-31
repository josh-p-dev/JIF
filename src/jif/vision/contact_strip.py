"""Contact-strip sampler for turning animated GIF/WebP media into validated still strips."""

from __future__ import annotations

import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageSequence, ImageStat
from smartscript_depot.multimodal.still_gate import (
    MAX_STILL_DIM,
    MIN_STILL_DIM,
    ContactStripMeta,
    validate_still_image,
)

_DEFAULT_FRAME_DURATION_MS = 100
_DELTA_THUMB_SIZE = (64, 64)


@dataclass(frozen=True)
class ContactStripArtifact:
    """Validated horizontal contact-strip artifact derived from an animation."""

    image_bytes: bytes
    mime_type: str
    width: int
    height: int
    meta: ContactStripMeta
    frame_indices: tuple[int, ...]


def _open_image(source: str | Path | bytes) -> Image.Image:
    if isinstance(source, (bytes, bytearray)):
        return Image.open(io.BytesIO(bytes(source)))
    return Image.open(Path(source))


def extract_animation_frames(source: str | Path | bytes) -> list[tuple[Image.Image, int]]:
    """Decode all frames of an animated GIF/WebP as RGB images with cumulative timestamps (ms).

    Static 1-frame images are handled gracefully and return a single ``(frame, 0)`` tuple.
    """
    frames: list[tuple[Image.Image, int]] = []
    elapsed_ms = 0
    with _open_image(source) as img:
        default_duration = int(img.info.get("duration") or _DEFAULT_FRAME_DURATION_MS)
        for frame in ImageSequence.Iterator(img):
            rgba = frame.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, (0, 0, 0))
            rgb.paste(rgba, mask=rgba.split()[3])
            frames.append((rgb, elapsed_ms))
            duration = frame.info.get("duration")
            step_ms = (
                int(duration)
                if duration is not None and int(duration) > 0
                else default_duration
            )
            if step_ms <= 0:
                step_ms = _DEFAULT_FRAME_DURATION_MS
            elapsed_ms += step_ms
    return frames


def _l1_frame_delta(prev_img: Image.Image, curr_img: Image.Image) -> float:
    """Compute mean L1 RGB pixel difference between two frames on a small thumbnail."""
    prev_thumb = prev_img.resize(_DELTA_THUMB_SIZE, Image.Resampling.BILINEAR)
    curr_thumb = curr_img.resize(_DELTA_THUMB_SIZE, Image.Resampling.BILINEAR)
    diff = ImageChops.difference(prev_thumb, curr_thumb)
    stat = ImageStat.Stat(diff)
    return float(sum(stat.mean))


def select_keyframe_indices(
    frames: Sequence[tuple[Image.Image, int]],
    max_frames: int = 5,
) -> list[int]:
    """Select sorted, deduplicated keyframe indices up to ``max_frames``.

    Prioritizes first frame (``0``), loop-seam/last frame (``n - 1``), midpoint,
    and highest frame-to-frame L1 pixel-delta peak frames.
    """
    n = len(frames)
    if n == 0 or max_frames <= 0:
        return []
    if n <= max_frames:
        return list(range(n))

    selected: list[int] = [0]
    if max_frames >= 2:
        selected.append(n - 1)
    if max_frames >= 3:
        mid = n // 2
        if mid not in selected:
            selected.append(mid)

    if len(selected) < max_frames:
        deltas: list[tuple[float, int]] = []
        for idx in range(1, n):
            score = _l1_frame_delta(frames[idx - 1][0], frames[idx][0])
            deltas.append((score, idx))
        deltas.sort(key=lambda item: (-item[0], item[1]))
        for _, idx in deltas:
            if len(selected) >= max_frames:
                break
            if idx not in selected:
                selected.append(idx)

    return sorted(selected)


def _compute_tile_size(src_w: int, src_h: int, count: int) -> tuple[int, int]:
    """Compute tile dimensions so the horizontal strip stays strictly within still-gate bounds."""
    tile_w = float(max(1, src_w))
    tile_h = float(max(1, src_h))

    if tile_h < MIN_STILL_DIM:
        scale = MIN_STILL_DIM / tile_h
        tile_w *= scale
        tile_h *= scale

    if tile_w * count < MIN_STILL_DIM:
        scale = MIN_STILL_DIM / (tile_w * count)
        tile_w *= scale
        tile_h *= scale

    if tile_w * count > MAX_STILL_DIM:
        scale = MAX_STILL_DIM / (tile_w * count)
        tile_w *= scale
        tile_h *= scale

    if tile_h > MAX_STILL_DIM:
        scale = MAX_STILL_DIM / tile_h
        tile_w *= scale
        tile_h *= scale

    min_tile_w = math.ceil(MIN_STILL_DIM / count)
    max_tile_w = MAX_STILL_DIM // count
    final_w = max(min_tile_w, min(max_tile_w, int(round(tile_w))))
    final_h = max(MIN_STILL_DIM, min(MAX_STILL_DIM, int(round(tile_h))))
    return final_w, final_h


def _draw_timestamp_badge(draw: ImageDraw.ImageDraw, x_offset: int, label: str) -> None:
    """Draw a high-contrast elapsed-ms badge at the top-left of a tile."""
    font = ImageFont.load_default()
    pad_x, pad_y = 6, 4
    margin = 6
    left = x_offset + margin
    top = margin
    bbox = draw.textbbox((left + pad_x, top + pad_y), label, font=font)
    box = (left, top, bbox[2] + pad_x, bbox[3] + pad_y)
    draw.rectangle(box, fill=(0, 0, 0), outline=(255, 255, 255), width=1)
    draw.text((left + pad_x, top + pad_y), label, fill=(255, 255, 255), font=font)


def build_contact_strip(
    source: str | Path | bytes,
    *,
    max_frames: int = 5,
    source_media_id: str | None = None,
    output_format: Literal["PNG", "JPEG"] = "PNG",
) -> ContactStripArtifact:
    """Build and validate a horizontal contact strip from an animated GIF/WebP or static image."""
    frames = extract_animation_frames(source)
    if not frames:
        raise ValueError("Source image contains no decodable frames")

    indices = select_keyframe_indices(frames, max_frames=max_frames)
    if not indices:
        raise ValueError("No keyframe indices selected for contact strip")

    src_w, src_h = frames[indices[0]][0].size
    tile_w, tile_h = _compute_tile_size(src_w, src_h, len(indices))
    strip_w = tile_w * len(indices)
    strip_h = tile_h

    canvas = Image.new("RGB", (strip_w, strip_h), (0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    last_index = len(frames) - 1
    timestamps_ms: list[int] = []
    for pos, frame_idx in enumerate(indices):
        img, ts_ms = frames[frame_idx]
        timestamps_ms.append(ts_ms)
        tile = img.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        x_offset = pos * tile_w
        canvas.paste(tile, (x_offset, 0))
        label = f"seam {ts_ms}ms" if frame_idx == last_index and len(indices) > 1 else f"{ts_ms}ms"
        _draw_timestamp_badge(draw, x_offset, label)

    buf = io.BytesIO()
    fmt = output_format.upper()
    if fmt == "JPEG":
        canvas.save(buf, format="JPEG", quality=92)
        mime_type = "image/jpeg"
    elif fmt == "PNG":
        canvas.save(buf, format="PNG")
        mime_type = "image/png"
    else:
        raise ValueError(f"Unsupported output_format: {output_format!r}")

    image_bytes = buf.getvalue()
    validate_still_image(image_bytes, mime_type)

    meta = ContactStripMeta(
        frame_count=len(indices),
        timestamps_ms=timestamps_ms,
        layout="horizontal",
        source_media_id=source_media_id,
    )
    return ContactStripArtifact(
        image_bytes=image_bytes,
        mime_type=mime_type,
        width=strip_w,
        height=strip_h,
        meta=meta,
        frame_indices=tuple(indices),
    )
