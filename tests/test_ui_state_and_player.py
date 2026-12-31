"""Tests for AnimatedGifSequence and OverlayState."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from jif.session import JifSession
from jif.stores.base import ReactionClip, StorePermissionError
from jif.ui.gif_player import (
    DEFAULT_FRAME_DURATION_MS,
    AnimatedGifSequence,
)
from jif.ui.state import OverlayState


def _make_gif_bytes(
    colors: list[tuple[int, int, int, int]],
    durations: list[int],
    size: tuple[int, int] = (320, 240),
) -> bytes:
    frames = [Image.new("RGBA", size, color) for color in colors]
    buf = BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
    )
    return buf.getvalue()


def _make_clip(
    clip_id: str,
    store_id: str = "local_folder",
    *,
    metadata: dict | None = None,
) -> ReactionClip:
    return ReactionClip(
        clip_id=clip_id,
        store_id=store_id,
        title=f"Clip {clip_id}",
        url_or_path=f"/tmp/{clip_id}.gif",
        metadata=metadata or {},
    )


def test_animated_gif_from_bytes_resizes_and_loops() -> None:
    data = _make_gif_bytes(
        colors=[(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)],
        durations=[100, 150, 200],
        size=(360, 270),
    )
    seq = AnimatedGifSequence.from_bytes(data, tile_size=(180, 135))

    assert seq.frame_count == 3
    assert seq.total_duration_ms == 450
    for frame in seq.frames:
        assert frame.image.mode == "RGBA"
        assert frame.image.width <= 180
        assert frame.image.height <= 135

    assert seq.frame_at(0) is seq.frames[0]
    assert seq.frame_at(99) is seq.frames[0]
    assert seq.frame_at(100) is seq.frames[1]
    assert seq.frame_at(250) is seq.frames[2]
    assert seq.frame_at(450) is seq.frames[0]
    assert seq.frame_at(550) is seq.frames[1]


def test_animated_gif_from_path_normalizes_tiny_durations(tmp_path: Path) -> None:
    gif_path = tmp_path / "tiny.gif"
    gif_path.write_bytes(
        _make_gif_bytes(
            colors=[(255, 255, 0, 255), (0, 255, 255, 255)],
            durations=[0, 10],
            size=(100, 100),
        )
    )
    seq = AnimatedGifSequence.from_path(gif_path, tile_size=(90, 90))

    assert seq.frame_count == 2
    assert all(f.duration_ms == DEFAULT_FRAME_DURATION_MS for f in seq.frames)
    assert seq.total_duration_ms == DEFAULT_FRAME_DURATION_MS * 2
    assert seq.advance_index(0) == 1
    assert seq.advance_index(1) == 0


def test_overlay_state_barge_in_rejects_stale_job_token() -> None:
    state = OverlayState(JifSession("s-barge"))
    tok1 = state.on_query_change("dramatic zoom")
    tok2 = state.on_query_change("side eye")

    assert tok2 > tok1
    assert state.query == "side eye"

    stale_ok = state.apply_search_results(tok1, blended=[_make_clip("old-1")])
    assert stale_ok is False
    assert state.blended_clips == []

    fresh_ok = state.apply_search_results(tok2, blended=[_make_clip("new-1")])
    assert fresh_ok is True
    assert [c.clip_id for c in state.visible_clips()] == ["new-1"]


def test_overlay_state_pin_exclude_remove_and_undo_revisions() -> None:
    state = OverlayState(JifSession("s-rev"))
    assert state.revision == 0

    state.pin_facet("clip-1", "deadpan")
    assert state.revision == 1
    assert len(state.session.pins) == 1

    state.exclude_facet("cringe")
    assert state.revision == 2
    assert state.session.avoid == ["cringe"]

    state.remove_exclude("cringe")
    assert state.revision == 3
    assert state.session.avoid == []

    restored = state.undo()
    assert restored.revision == 2
    assert state.revision == 2
    assert state.session.avoid == ["cringe"]

    restored = state.undo()
    assert restored.revision == 1
    assert state.session.avoid == []
    assert len(state.session.pins) == 1

    restored = state.undo()
    assert restored.revision == 0
    assert state.session.pins == []


def test_overlay_state_rejects_giphy_and_non_mixable_from_blended() -> None:
    state = OverlayState(JifSession("s-giphy"))
    tok = state.on_query_change("slow clap")

    giphy_clip = _make_clip("g-1", store_id="giphy_native")
    non_mix_clip = _make_clip("nm-1", store_id="partner_store", metadata={"can_mix": False})
    local_clip = _make_clip("l-1", store_id="local_folder")

    with pytest.raises(StorePermissionError):
        state.apply_search_results(tok, blended=[local_clip, giphy_clip])

    with pytest.raises(StorePermissionError):
        state.apply_search_results(tok, blended=[non_mix_clip])

    assert state.blended_clips == []

    ok = state.apply_search_results(
        tok,
        blended=[local_clip],
        giphy_native=[giphy_clip],
    )
    assert ok is True
    assert [c.clip_id for c in state.visible_clips()] == ["l-1"]

    state.switch_tab("giphy_native")
    assert [c.clip_id for c in state.visible_clips()] == ["g-1"]

    state.toggle_why_drawer("g-1")
    assert state.why_drawer_open is True
    assert state.selected_clip_id == "g-1"
    state.toggle_why_drawer()
    assert state.why_drawer_open is False
    assert state.selected_clip_id == "g-1"
