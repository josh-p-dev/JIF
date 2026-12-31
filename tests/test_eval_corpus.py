"""Tests for the E4.1 reaction GIF evaluation corpus and queries."""

from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from eval.corpus import (
    REQUIRED_FACET_FIELDS,
    REQUIRED_QUERY_FIELDS,
    fetch_wikimedia_reaction_corpus,
    generate_synthetic_reaction_corpus,
    load_benchmark_queries,
)


def test_benchmark_queries_schema_and_count() -> None:
    queries = load_benchmark_queries()
    assert len(queries) >= 24

    seen: set[str] = set()
    for entry in queries:
        for field in REQUIRED_QUERY_FIELDS:
            assert field in entry, f"Missing {field} in {entry}"
        assert entry["query_id"] not in seen
        seen.add(entry["query_id"])
        assert isinstance(entry["query"], str) and len(entry["query"].strip()) > 0
        facets = entry["expected_facets"]
        for facet in REQUIRED_FACET_FIELDS:
            assert facet in facets
        assert isinstance(facets["visual_cues"], list) and len(facets["visual_cues"]) > 0
        assert isinstance(entry["temporal_arc"], bool)
        assert isinstance(entry["relevant_tags"], list) and len(entry["relevant_tags"]) > 0
        assert isinstance(entry["distractor_tags"], list) and len(entry["distractor_tags"]) > 0


def test_generate_synthetic_reaction_corpus_creates_multiframe_gifs(tmp_path: Path) -> None:
    manifest = generate_synthetic_reaction_corpus(tmp_path, count=6)
    assert len(manifest) == 6
    assert (tmp_path / "manifest.json").exists()

    for item in manifest:
        gif_path = Path(item["path"])
        assert gif_path.exists()
        assert gif_path.name.startswith("clip_")
        assert gif_path.suffix == ".gif"
        with Image.open(gif_path) as img:
            assert getattr(img, "n_frames", 1) > 1
            assert img.format == "GIF"


def test_fetch_wikimedia_reaction_corpus_offline_no_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("Network access attempted while offline=True")

    monkeypatch.setattr(socket, "create_connection", _no_network)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)

    expected = [
        {
            "clip_id": "wm_123",
            "title": "File:Sample.gif",
            "filename": "wm_123.gif",
            "path": str(tmp_path / "wm_123.gif"),
            "source": "wikimedia-commons",
            "license": "CC0",
            "attribution": "Public Domain Author",
        }
    ]
    (tmp_path / "manifest.json").write_text(json.dumps(expected), encoding="utf-8")

    result = fetch_wikimedia_reaction_corpus(tmp_path, max_clips=10, offline=True)
    assert result == expected
