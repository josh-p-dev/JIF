"""Tests for the loopback-locked JIF local Web Studio."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from jif.pipeline import JifPipeline
from jif.stores.base import ReactionClip, StorePermissions
from jif.ui.web_studio import create_web_studio_server

# Minimal valid 1x1 GIF header/body.
_MINIMAL_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
    b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
    b"\x00\x02\x02D\x01\x00;"
)


class _StubStore:
    def __init__(
        self,
        store_id: str,
        permissions: StorePermissions,
        clips: list[ReactionClip],
    ) -> None:
        self.store_id = store_id
        self.permissions = permissions
        self._clips = list(clips)

    def search(self, query: str, *, limit: int = 20, offline: bool = False) -> list[ReactionClip]:
        del query, offline
        return self._clips[:limit]


@pytest.fixture
def studio_url(tmp_path: Path):
    gif_path = tmp_path / "blink.gif"
    gif_path.write_bytes(_MINIMAL_GIF)

    blended_clip = ReactionClip(
        clip_id="local_blink_1",
        store_id="local_folder",
        title="Slow Blink",
        url_or_path=str(gif_path),
        tags=("disbelief", "blink"),
    )
    giphy_clip = ReactionClip(
        clip_id="giphy_native_1",
        store_id="giphy_native",
        title="GIPHY Wave",
        url_or_path=str(gif_path),
        tags=("wave",),
        attribution="Powered by GIPHY",
    )

    local_store = _StubStore(
        "local_folder",
        StorePermissions(
            can_index=True,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=True,
            requires_attribution=False,
            privacy_class="local_only",
        ),
        [blended_clip],
    )
    giphy_store = _StubStore(
        "giphy_native",
        StorePermissions(
            can_index=False,
            can_reorder=False,
            can_mix=False,
            can_ai_infer=False,
            requires_attribution=True,
            privacy_class="cloud_native",
        ),
        [giphy_clip],
    )

    pipeline = JifPipeline(stores=[local_store, giphy_store], enable_vision=False)
    server = create_web_studio_server(
        pipeline,
        host="127.0.0.1",
        port=0,
        stores=[local_store, giphy_store],
        initial_clips=[blended_clip, giphy_clip],
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def test_non_loopback_bind_refused() -> None:
    pipeline = JifPipeline(stores=[], enable_vision=False)
    with pytest.raises(ValueError, match="non-loopback"):
        create_web_studio_server(pipeline, host="0.0.0.0", port=0)


def test_index_serves_dark_spa_with_giphy_tab(studio_url: str) -> None:
    with urllib.request.urlopen(f"{studio_url}/") as resp:
        assert resp.status == 200
        body = resp.read().decode("utf-8")
    assert "#12141a" in body
    assert "GIPHY (Native)" in body
    assert "Powered by GIPHY" in body


def test_health_endpoint(studio_url: str) -> None:
    with urllib.request.urlopen(f"{studio_url}/api/health") as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
    assert data["status"] == "ok"
    assert data["clip_count"] == 2


def test_search_isolates_giphy_native(studio_url: str) -> None:
    url = f"{studio_url}/api/search?q=blink&audience=work_slack&offline=1"
    with urllib.request.urlopen(url) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
    blended_ids = [c["clip_id"] for c in data["blended"]]
    giphy_ids = [c["clip_id"] for c in data["giphy_native"]]
    assert blended_ids == ["local_blink_1"]
    assert giphy_ids == ["giphy_native_1"]
    assert "why_by_clip" in data
    assert "scoring_mode" in data


def test_reply_radar_returns_sanitized_concepts(studio_url: str) -> None:
    payload = {"message": "Wait seriously? <script>alert(1)</script> we shipped!"}
    req = urllib.request.Request(
        f"{studio_url}/api/reply-radar",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
    assert isinstance(data["concepts"], list)
    assert len(data["concepts"]) >= 1
    assert "<script>" not in data["sanitized_message"]


def test_media_serves_registered_gif(studio_url: str) -> None:
    with urllib.request.urlopen(f"{studio_url}/media/local_blink_1") as resp:
        assert resp.status == 200
        assert resp.headers.get("Content-Type") == "image/gif"
        assert resp.read().startswith(b"GIF89a")


def test_media_rejects_path_traversal(studio_url: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(f"{studio_url}/media/../../etc/passwd")
    assert exc_info.value.code in (403, 404)
