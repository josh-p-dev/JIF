"""Pure-Pillow GIF Loop-Doctor forge."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageSequence


@dataclass(frozen=True)
class ForgeOptions:
    """Options controlling how a GIF is forged."""

    start_ms: int | None = None
    end_ms: int | None = None
    auto_peak_window_ms: int | None = None
    speed_factor: float = 1.0
    boomerang: bool = False
    top_caption: str = ""
    bottom_caption: str = ""
    max_bytes: int | None = None
    max_width: int | None = None
    colors: int = 256


@dataclass(frozen=True)
class ForgeResult:
    """Summary of a completed GIF forge operation."""

    output_path: Path
    input_bytes: int
    output_bytes: int
    frame_count: int
    duration_ms: int
    width: int
    height: int
    operations_applied: tuple[str, ...]


def _load_frames(input_path: Path) -> tuple[list[Image.Image], list[int]]:
    frames: list[Image.Image] = []
    durations: list[int] = []
    with Image.open(input_path) as im:
        default_duration = int(im.info.get("duration") or 100)
        if default_duration <= 0:
            default_duration = 100
        for frame in ImageSequence.Iterator(im):
            raw_dur = frame.info.get("duration", default_duration)
            dur = int(raw_dur) if raw_dur else 100
            if dur <= 0:
                dur = 100
            frames.append(frame.convert("RGBA").copy())
            durations.append(dur)
    if not frames:
        raise ValueError(f"No frames found in GIF: {input_path}")
    return frames, durations


def _mean_abs_diff(img_a: Image.Image, img_b: Image.Image) -> float:
    thumb_size = (64, 64)
    gray_a = img_a.convert("L").resize(thumb_size, Image.Resampling.BILINEAR)
    gray_b = img_b.convert("L").resize(thumb_size, Image.Resampling.BILINEAR)
    diff = ImageChops.difference(gray_a, gray_b)
    hist = diff.histogram()
    total_pixels = sum(hist)
    if total_pixels == 0:
        return 0.0
    return sum(value * count for value, count in enumerate(hist)) / total_pixels


def _find_peak_window(
    frames: list[Image.Image],
    durations: list[int],
    window_ms: int,
) -> tuple[int, int]:
    total_ms = sum(durations)
    if len(frames) <= 1 or window_ms >= total_ms:
        return 0, total_ms

    starts: list[int] = []
    cursor = 0
    for dur in durations:
        starts.append(cursor)
        cursor += dur

    peak_idx = 0
    peak_delta = -1.0
    for i in range(1, len(frames)):
        delta = _mean_abs_diff(frames[i - 1], frames[i])
        if delta > peak_delta:
            peak_delta = delta
            peak_idx = i

    peak_center_ms = starts[peak_idx] + durations[peak_idx] // 2
    start_ms = peak_center_ms - window_ms // 2
    end_ms = start_ms + window_ms

    if start_ms < 0:
        start_ms = 0
        end_ms = min(total_ms, window_ms)
    elif end_ms > total_ms:
        end_ms = total_ms
        start_ms = max(0, total_ms - window_ms)

    return start_ms, end_ms


def _trim_frames(
    frames: list[Image.Image],
    durations: list[int],
    start_ms: int | None,
    end_ms: int | None,
) -> tuple[list[Image.Image], list[int]]:
    total_ms = sum(durations)
    win_start = max(0, start_ms) if start_ms is not None else 0
    win_end = min(total_ms, end_ms) if end_ms is not None else total_ms

    selected_frames: list[Image.Image] = []
    selected_durations: list[int] = []
    cursor = 0
    for frame, dur in zip(frames, durations, strict=True):
        frame_start = cursor
        frame_end = cursor + dur
        cursor = frame_end
        if frame_end > win_start and frame_start < win_end:
            selected_frames.append(frame)
            selected_durations.append(dur)

    if not selected_frames:
        # Always keep at least 1 frame (closest to win_start).
        best_idx = 0
        cursor = 0
        for idx, dur in enumerate(durations):
            if cursor <= win_start < cursor + dur:
                best_idx = idx
                break
            if cursor + dur <= win_start:
                best_idx = idx
            cursor += dur
        selected_frames = [frames[best_idx]]
        selected_durations = [durations[best_idx]]

    return selected_frames, selected_durations


def _scale_frames(
    frames: list[Image.Image],
    width: int,
    height: int,
) -> list[Image.Image]:
    target_w = max(1, width)
    target_h = max(1, height)
    return [f.resize((target_w, target_h), Image.Resampling.LANCZOS) for f in frames]


def _draw_caption(
    frame: Image.Image,
    top_caption: str,
    bottom_caption: str,
) -> Image.Image:
    out = frame.copy()
    draw = ImageDraw.Draw(out)
    font = ImageFont.load_default()
    width, height = out.size
    stroke_width = 2
    margin = max(4, height // 24)

    if top_caption:
        bbox = draw.textbbox((0, 0), top_caption, font=font, stroke_width=stroke_width)
        text_w = bbox[2] - bbox[0]
        x = (width - text_w) // 2
        y = margin
        draw.text(
            (x, y),
            top_caption,
            font=font,
            fill="white",
            stroke_width=stroke_width,
            stroke_fill="black",
        )

    if bottom_caption:
        bbox = draw.textbbox((0, 0), bottom_caption, font=font, stroke_width=stroke_width)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        x = (width - text_w) // 2
        y = max(margin, height - text_h - margin)
        draw.text(
            (x, y),
            bottom_caption,
            font=font,
            fill="white",
            stroke_width=stroke_width,
            stroke_fill="black",
        )

    return out


def _encode_gif(
    frames: list[Image.Image],
    durations: list[int],
    colors: int,
) -> bytes:
    clamped_colors = max(2, min(256, int(colors)))
    palette_frames = [
        f.convert("RGB").quantize(colors=clamped_colors, method=Image.Quantize.MEDIANCUT)
        for f in frames
    ]
    buf = BytesIO()
    palette_frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=palette_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return buf.getvalue()


def _color_steps(start_colors: int) -> list[int]:
    clamped = max(2, min(256, int(start_colors)))
    steps = [clamped]
    for candidate in (256, 128, 64, 32, 16, 8, 4, 2):
        if candidate < clamped:
            steps.append(candidate)
    if steps[-1] != 2:
        steps.append(2)
    return steps


def forge_gif(
    input_path: Path,
    output_path: Path,
    options: ForgeOptions | None = None,
) -> ForgeResult:
    """Apply trimming, timing, boomerang, captioning, and size optimization to a GIF."""
    opts = options if options is not None else ForgeOptions()
    if opts.speed_factor <= 0:
        raise ValueError(f"speed_factor must be > 0, got {opts.speed_factor}")

    in_path = Path(input_path)
    out_path = Path(output_path)
    input_bytes = in_path.stat().st_size

    frames, durations = _load_frames(in_path)
    operations: list[str] = []

    if opts.auto_peak_window_ms is not None:
        if opts.auto_peak_window_ms <= 0:
            raise ValueError(
                f"auto_peak_window_ms must be > 0, got {opts.auto_peak_window_ms}"
            )
        peak_start, peak_end = _find_peak_window(
            frames, durations, opts.auto_peak_window_ms
        )
        frames, durations = _trim_frames(frames, durations, peak_start, peak_end)
        operations.append("auto_peak_window")
    elif opts.start_ms is not None or opts.end_ms is not None:
        frames, durations = _trim_frames(frames, durations, opts.start_ms, opts.end_ms)
        operations.append("trim")

    if opts.speed_factor != 1.0:
        durations = [max(20, round(d / opts.speed_factor)) for d in durations]
        operations.append("speed")

    if opts.boomerang and len(frames) > 2:
        frames = frames + [f.copy() for f in frames[-2:0:-1]]
        durations = durations + durations[-2:0:-1]
        operations.append("boomerang")

    if opts.max_width is not None and opts.max_width > 0:
        w, h = frames[0].size
        if w > opts.max_width:
            scale = opts.max_width / w
            new_h = max(1, round(h * scale))
            frames = _scale_frames(frames, opts.max_width, new_h)
            operations.append("max_width")

    if opts.top_caption or opts.bottom_caption:
        frames = [
            _draw_caption(f, opts.top_caption, opts.bottom_caption) for f in frames
        ]
        operations.append("caption")

    initial_colors = max(2, min(256, int(opts.colors)))
    data = _encode_gif(frames, durations, initial_colors)
    final_frames = frames

    if opts.max_bytes is not None and len(data) > opts.max_bytes:
        operations.append("max_bytes_optimize")
        working_frames = frames
        color_ladder = _color_steps(initial_colors)

        # First pass: reduce palette colors at current resolution.
        for c in color_ladder[1:]:
            data = _encode_gif(working_frames, durations, c)
            if len(data) <= opts.max_bytes:
                break

        # Second pass: iteratively downscale by 0.85x with decreasing palette if still too large.
        while len(data) > opts.max_bytes:
            w, h = working_frames[0].size
            if w <= 16 and h <= 16:
                break
            next_w = max(16, int(w * 0.85))
            next_h = max(16, int(h * 0.85))
            if (next_w, next_h) == (w, h):
                break
            working_frames = _scale_frames(working_frames, next_w, next_h)
            for c in color_ladder:
                data = _encode_gif(working_frames, durations, c)
                if len(data) <= opts.max_bytes:
                    break
        final_frames = working_frames

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)

    width, height = final_frames[0].size
    return ForgeResult(
        output_path=out_path,
        input_bytes=input_bytes,
        output_bytes=len(data),
        frame_count=len(final_frames),
        duration_ms=sum(durations),
        width=width,
        height=height,
        operations_applied=tuple(operations),
    )
