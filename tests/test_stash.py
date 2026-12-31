"""Tests for ReactionStash and animated media magic-byte detection."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from jif.stash import ReactionStash, detect_animated_media_format
from jif.stores.local_folder import LocalReactionStore


def _make_gif_bytes(color_a: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    frame1 = Image.new("RGB", (8, 8), color_a)
    frame2 = Image.new("RGB", (8, 8), (0, 0, 255))
    buf = io.BytesIO()
    frame1.save(
        buf,
        format="GIF",
        save_all=True,
        append_images=[frame2],
        duration=100,
        loop=0,
    )
    return buf.getvalue()


def test_detect_animated_media_format() -> None:
    assert detect_animated_media_format(_make_gif_bytes()) == "gif"
    assert detect_animated_media_format(b"GIF87a\x01\x00\x01\x00") == "gif"
    assert detect_animated_media_format(b"RIFF\x12\x00\x00\x00WEBP") == "webp"

    with pytest.raises(ValueError, match="Empty"):
        detect_animated_media_format(b"")
    with pytest.raises(ValueError, match="Invalid"):
        detect_animated_media_format(b"<html><body>not a gif</body></html>")
    with pytest.raises(ValueError, match="Invalid"):
        detect_animated_media_format(b"NOT_MEDIA_BYTES")


def test_save_from_file_and_fts5_search(tmp_path: Path) -> None:
    src_gif = tmp_path / "party_parrot.gif"
    src_gif.write_bytes(_make_gif_bytes())

    stash_dir = tmp_path / "stash"
    store = LocalReactionStore(":memory:")
    stash = ReactionStash(stash_dir, store=store)

    result = stash.save_from_file(
        src_gif,
        title="Party Parrot Celebration",
        tags=("celebration", "parrot"),
        note="Use when tests turn green",
        attribution="local",
    )

    assert result["deduplicated"] is False
    assert result["format"] == "gif"
    media_path = Path(result["path"])
    sidecar_path = Path(result["sidecar_path"])
    assert media_path.exists()
    assert sidecar_path.exists()

    meta = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert meta["title"] == "Party Parrot Celebration"
    assert meta["tags"] == ["celebration", "parrot"]
    assert meta["description"] == "Use when tests turn green"
    assert meta["note"] == "Use when tests turn green"
    assert meta["attribution"] == "local"
    assert meta["sha256"] == result["sha256"]
    assert meta["format"] == "gif"
    assert meta["source_path"] == str(src_gif)

    hits = store.search("parrot celebration")
    assert len(hits) == 1
    assert hits[0].title == "Party Parrot Celebration"


def test_save_from_url_and_deduplication(tmp_path: Path) -> None:
    gif_bytes = _make_gif_bytes((0, 255, 0))
    calls: list[str] = []

    def fake_http(url: str) -> bytes:
        calls.append(url)
        return gif_bytes

    stash_dir = tmp_path / "stash"
    store = LocalReactionStore(":memory:")
    stash = ReactionStash(stash_dir, store=store)

    first = stash.save_from_url(
        "https://example.com/assets/high_five.gif",
        title="High Five",
        tags=("teamwork",),
        note="Nice PR",
        http_client=fake_http,
    )
    second = stash.save_from_url(
        "https://example.com/assets/high_five_copy.gif",
        title="High Five Copy",
        http_client=fake_http,
    )

    assert len(calls) == 2
    assert first["deduplicated"] is False
    assert second["deduplicated"] is True
    assert second["path"] == first["path"]
    assert len(list(stash_dir.glob("*.gif"))) == 1
    assert len(list(stash_dir.glob("*.json"))) == 1


def test_save_from_file_rejects_invalid_bytes(tmp_path: Path) -> None:
    bad_file = tmp_path / "fake.gif"
    bad_file.write_bytes(b"<!DOCTYPE html><html>nope</html>")

    stash = ReactionStash(tmp_path / "stash")
    with pytest.raises(ValueError, match="Invalid"):
        stash.save_from_file(bad_file)


def test_save_from_url_offline_zero_sockets(tmp_path: Path) -> None:
    called = False

    def forbidden_http(_url: str) -> bytes:
        nonlocal called
        called = True
        return b""

    stash = ReactionStash(tmp_path / "stash")
    with pytest.raises(PermissionError):
        stash.save_from_url(
            "https://example.com/clip.gif",
            offline=True,
            http_client=forbidden_http,
        )
    assert called is False


def test_save_from_url_rejects_invalid_scheme(tmp_path: Path) -> None:
    stash = ReactionStash(tmp_path / "stash")
    with pytest.raises(ValueError, match="scheme"):
        stash.save_from_url("file:///etc/passwd")
    with pytest.raises(ValueError, match="scheme"):
        stash.save_from_url("ftp://example.com/clip.gif")
