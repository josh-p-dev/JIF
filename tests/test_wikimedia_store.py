"""Tests for WikimediaCommonsStore permissions, parsing, attribution, and offline cache."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from jif.stores.wikimedia import WikimediaCommonsStore


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeHttpClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> _FakeResponse:
        self.calls.append(
            {"url": url, "params": params, "headers": headers, "timeout": timeout}
        )
        return _FakeResponse(self.payload)


def _sample_payload() -> dict[str, Any]:
    return {
        "query": {
            "pages": {
                "12345": {
                    "pageid": 12345,
                    "title": "File:Cat_funny_reaction.gif",
                    "imageinfo": [
                        {
                            "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Cat_funny_reaction.gif",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Cat_funny_reaction.gif",
                            "mime": "image/gif",
                            "width": 320,
                            "height": 240,
                            "size": 54321,
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                "Artist": {
                                    "value": (
                                        '<a href="https://commons.wikimedia.org/wiki/User:Alice">'
                                        "Alice</a> &amp; Bob"
                                    )
                                },
                                "ImageDescription": {
                                    "value": "<p>A <b>funny</b> orange cat &quot;reacting&quot;</p>"
                                },
                            },
                        }
                    ],
                }
            }
        }
    }


def _block_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _deny(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Network socket access is forbidden in offline mode")

    monkeypatch.setattr(socket, "create_connection", _deny)
    monkeypatch.setattr(socket.socket, "connect", _deny)


def test_permissions_contract() -> None:
    perms = WikimediaCommonsStore.permissions
    assert perms.can_index is True
    assert perms.can_reorder is True
    assert perms.can_mix is True
    assert perms.can_ai_infer is True
    assert perms.requires_attribution is True
    assert perms.privacy_class == "external_public"


def test_search_parses_response_and_strips_html(tmp_path: Path) -> None:
    client = _FakeHttpClient(_sample_payload())
    store = WikimediaCommonsStore(
        http_client=client,
        cache_dir=tmp_path,
        min_interval_s=0.0,
    )

    clips = store.search("cat", limit=5)

    assert len(client.calls) == 1
    assert client.calls[0]["params"]["gsrsearch"] == "cat filemime:image/gif"
    assert client.calls[0]["params"]["gsrlimit"] == 5

    assert len(clips) == 1
    clip = clips[0]
    assert clip.clip_id == "wikimedia:12345"
    assert clip.store_id == "wikimedia"
    assert clip.title == "Cat funny reaction"
    assert clip.url_or_path.endswith("Cat_funny_reaction.gif")
    assert clip.description == 'A funny orange cat "reacting"'
    assert clip.attribution == "Alice & Bob (CC BY-SA 4.0) via Wikimedia Commons"
    assert clip.metadata["license"] == "CC BY-SA 4.0"
    assert clip.metadata["artist"] == "Alice & Bob"
    assert clip.metadata["can_ai_infer"] is True
    assert "cat" in clip.tags


def test_offline_cache_hit_never_opens_sockets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeHttpClient(_sample_payload())
    writer = WikimediaCommonsStore(
        http_client=client,
        cache_dir=tmp_path,
        min_interval_s=0.0,
    )
    online_clips = writer.search("cat", limit=3)
    assert len(online_clips) == 1

    _block_sockets(monkeypatch)
    offline_store = WikimediaCommonsStore(
        http_client=None,
        cache_dir=tmp_path,
        min_interval_s=0.0,
    )
    cached_clips = offline_store.search("cat", limit=3, offline=True)

    assert cached_clips == online_clips
    assert cached_clips[0].attribution == "Alice & Bob (CC BY-SA 4.0) via Wikimedia Commons"


def test_offline_uncached_returns_empty_without_sockets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_sockets(monkeypatch)
    store = WikimediaCommonsStore(
        http_client=None,
        cache_dir=tmp_path,
        min_interval_s=0.0,
    )

    assert store.search("nonexistent-query", limit=3, offline=True) == []
