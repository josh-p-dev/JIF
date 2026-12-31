"""Animated GIF/WebP decoder and frame-sequence player for JIF overlay tiles."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageSequence

DEFAULT_TILE_SIZE: tuple[int, int] = (180, 135)
MIN_FRAME_DURATION_MS: int = 20
DEFAULT_FRAME_DURATION_MS: int = 80


@dataclass(frozen=True)
class DecodedFrame:
    """Single composited RGBA frame with a normalized playback duration."""

    image: Image.Image
    duration_ms: int


def _normalize_duration(raw_duration: object) -> int:
    if isinstance(raw_duration, (int, float)) and raw_duration >= MIN_FRAME_DURATION_MS:
        return int(raw_duration)
    return DEFAULT_FRAME_DURATION_MS


def _decode_image(img: Image.Image, tile_size: tuple[int, int]) -> tuple[DecodedFrame, ...]:
    tile_w, tile_h = tile_size
    if tile_w <= 0 or tile_h <= 0:
        raise ValueError(f"tile_size dimensions must be positive, got {tile_size!r}")

    frames: list[DecodedFrame] = []
    for raw_frame in ImageSequence.Iterator(img):
        rgba = raw_frame.convert("RGBA")
        rgba.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
        duration_ms = _normalize_duration(raw_frame.info.get("duration"))
        frames.append(DecodedFrame(image=rgba, duration_ms=duration_ms))

    if not frames:
        raise ValueError("Animated image contains no decodable frames")

    return tuple(frames)


class AnimatedGifSequence:
    """Looping sequence of decoded, aspect-ratio-preserving RGBA frames."""

    def __init__(self, frames: tuple[DecodedFrame, ...]) -> None:
        if not frames:
            raise ValueError("AnimatedGifSequence requires at least one frame")
        self._frames: tuple[DecodedFrame, ...] = frames
        self._total_duration_ms: int = sum(frame.duration_ms for frame in frames)

    @property
    def frames(self) -> tuple[DecodedFrame, ...]:
        return self._frames

    @property
    def frame_count(self) -> int:
        return len(self._frames)

    @property
    def total_duration_ms(self) -> int:
        return self._total_duration_ms

    def frame_at(self, elapsed_ms: int) -> DecodedFrame:
        """Return the active frame at ``elapsed_ms``, wrapping for smooth looping."""
        wrapped = elapsed_ms % self._total_duration_ms
        cursor = 0
        for frame in self._frames:
            cursor += frame.duration_ms
            if wrapped < cursor:
                return frame
        return self._frames[-1]

    def advance_index(self, current: int) -> int:
        """Return the next frame index, wrapping around ``frame_count``."""
        return (current + 1) % len(self._frames)

    @classmethod
    def from_path(
        cls,
        path: str | Path,
        tile_size: tuple[int, int] = DEFAULT_TILE_SIZE,
    ) -> AnimatedGifSequence:
        with Image.open(Path(path)) as img:
            return cls(_decode_image(img, tile_size))

    @classmethod
    def from_bytes(
        cls,
        data: bytes,
        tile_size: tuple[int, int] = DEFAULT_TILE_SIZE,
    ) -> AnimatedGifSequence:
        with Image.open(BytesIO(data)) as img:
            return cls(_decode_image(img, tile_size))
