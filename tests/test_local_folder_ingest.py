from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from jif.stores.local_folder import LocalReactionStore, inspect_media_file


def _make_animated_gif(path: Path, *, frames: int = 3, duration_ms: int = 80) -> None:
    imgs = [
        Image.new("RGB", (16, 12), color=(i * 70 % 255, 100, 180))
        for i in range(frames)
    ]
    imgs[0].save(
        path,
        save_all=True,
        append_images=imgs[1:],
        duration=duration_ms,
        loop=0,
    )


def _make_animated_webp(path: Path, *, frames: int = 4, duration_ms: int = 60) -> None:
    imgs = [
        Image.new("RGB", (20, 10), color=(50, i * 50 % 255, 200))
        for i in range(frames)
    ]
    imgs[0].save(
        path,
        save_all=True,
        append_images=imgs[1:],
        duration=duration_ms,
        loop=0,
    )


def test_inspect_media_file_gif_and_webp(tmp_path: Path) -> None:
    gif_path = tmp_path / "party_cat.gif"
    webp_path = tmp_path / "wave_dog.webp"
    _make_animated_gif(gif_path, frames=3, duration_ms=80)
    _make_animated_webp(webp_path, frames=4, duration_ms=60)

    gif_info = inspect_media_file(gif_path)
    assert gif_info["width"] == 16
    assert gif_info["height"] == 12
    assert gif_info["frame_count"] == 3
    assert gif_info["duration_ms"] == 240
    assert gif_info["is_animated"] is True
    assert gif_info["format"] == "GIF"
    assert len(gif_info["sha256"]) == 64
    assert gif_info["size_bytes"] == gif_path.stat().st_size

    webp_info = inspect_media_file(webp_path)
    assert webp_info["width"] == 20
    assert webp_info["height"] == 10
    assert webp_info["frame_count"] == 4
    assert webp_info["duration_ms"] == 400
    assert webp_info["is_animated"] is True
    assert webp_info["format"] == "WEBP"
    assert len(webp_info["sha256"]) == 64
    assert webp_info["size_bytes"] == webp_path.stat().st_size


def test_ingest_folder_incremental_dedup_sidecar_prune_and_fts(tmp_path: Path) -> None:
    media_dir = tmp_path / "reactions"
    sub_dir = media_dir / "cats"
    sub_dir.mkdir(parents=True)

    gif_path = sub_dir / "happy_cat.gif"
    _make_animated_gif(gif_path, frames=3, duration_ms=90)

    webp_path = media_dir / "slow_clap.webp"
    _make_animated_webp(webp_path, frames=2, duration_ms=110)
    sidecar_path = media_dir / "slow_clap.json"
    sidecar_path.write_text(
        json.dumps(
            {
                "title": "Legend Slow Clap",
                "tags": ["applause", "sarcastic"],
                "description": "Dramatic slow clapping reaction",
                "attribution": "Local Vault",
            }
        ),
        encoding="utf-8",
    )

    # Identical binary copy for SHA-256 deduplication.
    dup_path = media_dir / "happy_cat_copy.gif"
    dup_path.write_bytes(gif_path.read_bytes())

    store = LocalReactionStore(tmp_path / "index.db")

    first = store.ingest_folder(media_dir, recursive=True, prune=False)
    assert first == {"indexed": 2, "skipped": 0, "pruned": 0, "duplicates": 1}
    assert store.count() == 2

    # Incremental second run skips all unchanged files (including the duplicate file_index entry).
    second = store.ingest_folder(media_dir, recursive=True, prune=False)
    assert second == {"indexed": 0, "skipped": 3, "pruned": 0, "duplicates": 0}
    assert store.count() == 2

    # FTS5 search finds sidecar metadata and derived filename/folder metadata.
    clap_hits = store.search("applause")
    assert len(clap_hits) == 1
    clap = clap_hits[0]
    assert clap.title == "Legend Slow Clap"
    assert clap.description == "Dramatic slow clapping reaction"
    assert clap.attribution == "Local Vault"
    assert clap.metadata["can_ai_infer"] is True
    assert clap.metadata["frame_count"] == 2
    assert clap.metadata["duration_ms"] == 200

    cat_hits = store.search("cats")
    assert len(cat_hits) == 1
    cat = cat_hits[0]
    assert cat.title == "Happy Cat"
    assert "cats" in cat.tags
    assert store.get_clip(cat.clip_id) is not None
    assert store.get_clip("nonexistent-id") is None

    # Delete original webp and prune=True removes it from file_index, clips, and clips_fts.
    webp_path.unlink()
    third = store.ingest_folder(media_dir, recursive=True, prune=True)
    assert third == {"indexed": 0, "skipped": 2, "pruned": 1, "duplicates": 0}
    assert store.count() == 1
    assert store.search("applause") == []

    store.close()
