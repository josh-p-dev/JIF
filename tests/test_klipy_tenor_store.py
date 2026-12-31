"""Tests for KlipyTenorStore: permissions, Tenor-v2 parsing, and offline zero-socket fencing."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from jif.stores.base import assert_store_allows
from jif.stores.klipy_tenor import KLIPY_API_ENDPOINT, KlipyTenorStore


class _FakeHttpClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "url": url,
                "params": dict(params or {}),
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        return self.payload


_SAMPLE_PAYLOAD: dict[str, Any] = {
    "results": [
        {
            "id": "12345",
            "title": "Slow Clap",
            "content_description": "A dramatic slow clap reaction",
            "tags": ["applause", "sarcasm", "clap"],
            "media_formats": {
                "gif": {"url": "https://cdn.klipy.example/12345.gif", "dims": [480, 270]},
                "tinygif": {"url": "https://cdn.klipy.example/12345-tiny.gif", "dims": [220, 124]},
                "webp": {"url": "https://cdn.klipy.example/12345.webp", "dims": [480, 270]},
                "mp4": {"url": "https://cdn.klipy.example/12345.mp4", "dims": [480, 270]},
            },
        },
        {
            "id": "67890",
            "title": "",
            "content_description": "Excited thumbs up",
            "tags": ["thumbsup"],
            "media_formats": {
                "gif": {"url": "https://cdn.klipy.example/67890.gif", "dims": [320, 240]},
                "mp4": {"url": "https://cdn.klipy.example/67890.mp4", "dims": [320, 240]},
            },
        },
    ]
}


def test_default_permissions_are_tos_conservative() -> None:
    store = KlipyTenorStore()
    assert store.provider_name == "klipy"
    assert store.store_id == "klipy"
    assert store.base_url == KLIPY_API_ENDPOINT
    assert store.permissions.can_index is False
    assert store.permissions.can_reorder is True
    assert store.permissions.can_mix is True
    assert store.permissions.can_ai_infer is False
    assert store.permissions.requires_attribution is True
    assert store.permissions.privacy_class == "external_public"

    with pytest.raises(PermissionError):
        assert_store_allows(store, "can_ai_infer")


def test_allow_ai_infer_opt_in() -> None:
    store = KlipyTenorStore(allow_ai_infer=True)
    assert store.permissions.can_ai_infer is True
    assert_store_allows(store, "can_ai_infer")


def test_klipy_search_parsing_and_metadata(tmp_path: Path) -> None:
    client = _FakeHttpClient(_SAMPLE_PAYLOAD)
    store = KlipyTenorStore(
        api_key="secret-test-key",
        http_client=client,
        cache_dir=tmp_path / "cache",
        min_interval_s=0.0,
    )

    clips = store.search("clap", limit=10)
    assert len(clips) == 2

    # Verify outbound request parameters and polite User-Agent
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["url"] == KLIPY_API_ENDPOINT
    assert call["params"]["q"] == "clap"
    assert call["params"]["limit"] == 10
    assert call["params"]["key"] == "secret-test-key"
    assert "JIF/" in call["headers"]["User-Agent"]

    first = clips[0]
    assert first.clip_id == "klipy:12345"
    assert first.store_id == "klipy"
    assert first.title == "Slow Clap"
    assert first.description == "A dramatic slow clap reaction"
    assert first.url_or_path == "https://cdn.klipy.example/12345.gif"
    assert first.attribution == "via KLIPY"
    assert "applause" in first.tags
    assert "sarcasm" in first.tags
    assert "clap" in first.tags
    assert first.metadata["width"] == 480
    assert first.metadata["height"] == 270
    assert first.metadata["mp4_url"] == "https://cdn.klipy.example/12345.mp4"
    assert first.metadata["webp_url"] == "https://cdn.klipy.example/12345.webp"
    assert first.metadata["can_ai_infer"] is False
    assert isinstance(first.metadata["media_formats"], dict)

    # Empty title falls back to content_description
    second = clips[1]
    assert second.clip_id == "klipy:67890"
    assert second.title == "Excited thumbs up"
    assert second.metadata["width"] == 320
    assert second.metadata["height"] == 240
    assert second.metadata["webp_url"] == ""
    assert second.metadata["mp4_url"] == "https://cdn.klipy.example/67890.mp4"


def test_tenor_provider_configuration() -> None:
    custom_url = "https://tenor.googleapis.com/v2/search"
    client = _FakeHttpClient(_SAMPLE_PAYLOAD)
    store = KlipyTenorStore(
        provider_name="tenor",
        base_url=custom_url,
        http_client=client,
        min_interval_s=0.0,
    )

    assert store.provider_name == "tenor"
    assert store.store_id == "tenor"
    assert store.base_url == custom_url

    clips = store.search("clap", limit=5)
    assert len(clips) == 2
    assert client.calls[0]["url"] == custom_url
    assert clips[0].clip_id == "tenor:12345"
    assert clips[0].attribution == "via Tenor"


def test_offline_cache_hit_zero_sockets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_dir = tmp_path / "cache"
    client = _FakeHttpClient(_SAMPLE_PAYLOAD)
    online_store = KlipyTenorStore(
        http_client=client,
        cache_dir=cache_dir,
        min_interval_s=0.0,
    )
    online_clips = online_store.search("clap", limit=10)
    assert len(online_clips) == 2

    def _forbid_socket(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Network socket access is forbidden in offline=True mode")

    monkeypatch.setattr(socket, "socket", _forbid_socket)
    monkeypatch.setattr(socket, "create_connection", _forbid_socket)

    offline_store = KlipyTenorStore(cache_dir=cache_dir, min_interval_s=0.0)
    cached_clips = offline_store.search("clap", limit=10, offline=True)
    assert len(cached_clips) == 2
    assert cached_clips[0].clip_id == "klipy:12345"
    assert cached_clips[0].attribution == "via KLIPY"


def test_offline_uncached_returns_empty_zero_sockets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid_socket(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Network socket access is forbidden in offline=True mode")

    monkeypatch.setattr(socket, "socket", _forbid_socket)
    monkeypatch.setattr(socket, "create_connection", _forbid_socket)

    offline_store = KlipyTenorStore(cache_dir=tmp_path / "empty-cache", min_interval_s=0.0)
    assert offline_store.search("never-cached", limit=5, offline=True) == []
