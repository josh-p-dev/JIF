"""Tests for jif.vision.video_judge."""

from __future__ import annotations

import pytest
from smartscript_depot.multimodal.video_judge import (
    VideoBackendDescriptor,
    assert_video_capable_backend,
)

from jif.contracts import VisualRubric
from jif.stores.base import ReactionClip, StorePermissionError, StorePermissions
from jif.stores.giphy_native import GiphyNativeStore
from jif.vision.video_judge import (
    TemporalJudgment,
    antigravity_video_backend,
    default_openrouter_video_backend,
    detect_available_video_backends,
    judge_clip_temporal,
    needs_temporal_judge,
    resolve_default_video_backend,
)


class _DummyStore:
    def __init__(self, store_id: str, can_ai_infer: bool) -> None:
        self.store_id = store_id
        self.permissions = StorePermissions(
            can_index=True,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=can_ai_infer,
            requires_attribution=False,
            privacy_class="local_only",
        )


def _local_clip(clip_id: str = "clip-1", store_id: str = "local-folder") -> ReactionClip:
    return ReactionClip(
        clip_id=clip_id,
        store_id=store_id,
        title="Slow nod reaction",
        url_or_path="file:///tmp/slow_nod.mp4",
    )


def test_default_openrouter_video_backend_is_video_capable() -> None:
    backend = default_openrouter_video_backend()
    assert backend.kind == "http"
    assert backend.name == "openrouter-gemini-video"
    assert backend.model == "google/gemini-3.8-flash"
    assert backend.endpoint == "https://openrouter.ai/api/v1/chat/completions"
    assert backend.api_key_env == "OPENROUTER_API_KEY"
    assert backend.price_floor is False
    assert_video_capable_backend(backend)


def test_giphy_clip_store_id_rejected_before_media_access() -> None:
    called = False

    def _transport(endpoint, payload, headers, timeout_s):
        nonlocal called
        called = True
        return {}

    clip = _local_clip(store_id="giphy_native")
    with pytest.raises(StorePermissionError):
        judge_clip_temporal(clip, query="slow nod", transport=_transport)
    assert called is False


def test_giphy_store_instance_rejected_before_media_access() -> None:
    called = False

    def _transport(endpoint, payload, headers, timeout_s):
        nonlocal called
        called = True
        return {}

    clip = _local_clip(store_id="custom")
    store = GiphyNativeStore()
    with pytest.raises(StorePermissionError):
        judge_clip_temporal(clip, query="slow nod", store=store, transport=_transport)
    assert called is False


def test_store_with_can_ai_infer_false_rejected() -> None:
    clip = _local_clip(store_id="restricted")
    store = _DummyStore("restricted", can_ai_infer=False)
    with pytest.raises(StorePermissionError):
        judge_clip_temporal(clip, query="slow nod", store=store)


def test_needs_temporal_judge_heuristics() -> None:
    assert needs_temporal_judge("slow nod after a pause", ()) is True
    assert needs_temporal_judge("eye-roll reaction", ()) is True
    assert needs_temporal_judge(
        "happy cat",
        [
            VisualRubric(
                facet="timing",
                question="Does it escalate before freezing?",
                levels=["no", "yes"],
            )
        ],
    ) is True
    assert needs_temporal_judge("smiling thumbs up", ()) is False
    assert needs_temporal_judge(
        "confetti",
        [VisualRubric(facet="mood", question="Is it celebratory?", levels=["no", "yes"])],
    ) is False


def test_offline_fallback_uses_no_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    clip = _local_clip()
    result = judge_clip_temporal(clip, query="slow nod", offline=True)
    assert isinstance(result, TemporalJudgment)
    assert result.clip_id == clip.clip_id
    assert result.score == 0.5
    assert result.verdict == "offline_fallback"
    assert result.mode == "offline_fallback"


def test_missing_api_key_falls_back_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIF_VIDEO_BACKEND", "openrouter")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    clip = _local_clip()
    result = judge_clip_temporal(clip, query="slow nod")
    assert result.score == 0.5
    assert result.verdict == "offline_fallback"
    assert result.mode == "offline_fallback"


def test_injectable_transport_scores_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    seen: list[dict] = []

    def _transport(endpoint, payload, headers, timeout_s):
        seen.append({"endpoint": endpoint, "payload": payload, "headers": headers})
        return {"choices": [{"message": {"content": "strong"}}]}

    clip = _local_clip()
    store = _DummyStore("local-folder", can_ai_infer=True)
    result = judge_clip_temporal(
        clip,
        query="slow nod",
        store=store,
        transport=_transport,
    )
    assert len(seen) == 1
    assert result.score == 1.0
    assert result.verdict == "strong"
    assert result.mode == "live"
    assert result.backend_name == "openrouter-gemini-video"


def test_injectable_transport_numeric_score() -> None:
    backend = VideoBackendDescriptor(
        kind="http",
        name="custom-video",
        model="google/gemini-2.5-flash",
        endpoint="https://example.invalid/v1/chat/completions",
        api_key_env=None,
    )

    def _transport(endpoint, payload, headers, timeout_s):
        return {"choices": [{"message": {"content": "0.72"}}]}

    result = judge_clip_temporal(
        _local_clip(),
        query="zoom in then blink",
        backend=backend,
        transport=_transport,
    )
    assert result.score == pytest.approx(0.72)
    assert result.verdict == "0.72"
    assert result.mode == "live"


def test_runtime_error_falls_back_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def _failing_transport(endpoint, payload, headers, timeout_s):
        raise RuntimeError("HTTP 404: provider unavailable")

    clip = _local_clip()
    result = judge_clip_temporal(
        clip,
        query="slow nod",
        transport=_failing_transport,
    )
    assert result.clip_id == clip.clip_id
    assert result.score == 0.5
    assert result.verdict == "error_fallback"
    assert result.mode == "error_fallback"
    assert result.backend_name == "openrouter-gemini-video"
    assert result.model == "google/gemini-3.8-flash"
    assert result.reason is not None and "HTTP 404" in result.reason


def test_subscription_first_auto_resolution_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JIF_VIDEO_BACKEND", raising=False)

    # All available -> agy wins
    b = resolve_default_video_backend(which_fn=lambda name: f"/usr/bin/{name}")
    assert b.name == "antigravity-subscription-video"
    assert b.kind == "process"

    # codex + gemini -> codex wins
    b = resolve_default_video_backend(
        which_fn=lambda name: f"/usr/bin/{name}" if name in ("codex", "gemini") else None
    )
    assert b.name == "codex-subscription-video"
    assert b.kind == "process"

    # only gemini -> gemini_cli wins
    b = resolve_default_video_backend(
        which_fn=lambda name: "/usr/bin/gemini" if name == "gemini" else None
    )
    assert b.name == "gemini-cli-subscription-video"
    assert b.kind == "process"

    # none -> falls back to openrouter HTTP
    b = resolve_default_video_backend(which_fn=lambda _name: None)
    assert b.name == "openrouter-gemini-video"
    assert b.kind == "http"


def test_jif_video_backend_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIF_VIDEO_BACKEND", "openrouter")
    assert (
        resolve_default_video_backend(which_fn=lambda name: f"/usr/bin/{name}").name
        == "openrouter-gemini-video"
    )

    monkeypatch.setenv("JIF_VIDEO_BACKEND", "codex")
    assert (
        resolve_default_video_backend(which_fn=lambda _name: None).name
        == "codex-subscription-video"
    )

    monkeypatch.setenv("JIF_VIDEO_BACKEND", "agy")
    assert (
        resolve_default_video_backend(which_fn=lambda _name: None).name
        == "antigravity-subscription-video"
    )

    detected = detect_available_video_backends(
        which_fn=lambda name: "/bin/agy" if name == "agy" else None
    )
    assert any(item["id"] == "agy" and item["available"] is True for item in detected)
    assert any(item["id"] == "codex" and item["available"] is False for item in detected)


def test_process_backend_runs_without_openrouter_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    seen_argv: list[list[str]] = []

    def _runner(argv, timeout_s=None):
        seen_argv.append(list(argv))
        return subprocess.CompletedProcess(
            argv,
            0,
            stdout='{"verdict": "yes", "score": 0.9, "reason": "clear slow nod"}',
            stderr="",
        )

    backend = antigravity_video_backend(binary="/usr/bin/agy")
    result = judge_clip_temporal(
        _local_clip(),
        query="slow nod",
        backend=backend,
        runner=_runner,
    )
    assert len(seen_argv) == 1
    assert seen_argv[0][0] == "/usr/bin/agy"
    assert result.mode == "live"
    assert result.backend_name == "antigravity-subscription-video"
