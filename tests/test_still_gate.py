"""Unit tests for ``jif.vision.still_gate``."""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from jif.contracts import VisualRubric
from jif.stores.base import ReactionClip, StorePermissionError, StorePermissions
from jif.vision.still_gate import (
    StillGateScore,
    _normalize_image_for_jev,
    assert_clip_ai_allowed,
    rubrics_to_still_questions,
    score_clip_still_gate,
)


def _make_png_bytes(width: int = 320, height: int = 320) -> bytes:
    img = Image.new("RGB", (width, height), color=(24, 128, 220))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _local_clip(**overrides: Any) -> ReactionClip:
    data: dict[str, Any] = {
        "clip_id": "clip-1",
        "store_id": "local_folder",
        "title": "Happy slow clap",
        "url_or_path": "/tmp/clap.gif",
        "tags": ("clap", "celebrate", "happy"),
        "description": "Enthusiastic slow clap reaction",
        "metadata": {"can_ai_infer": True},
    }
    data.update(overrides)
    return ReactionClip(**data)


def _sample_rubrics() -> list[VisualRubric]:
    return [
        VisualRubric(
            facet="energy",
            question="How high is the visual energy?",
            levels=["low", "medium", "high"],
        ),
        VisualRubric(
            facet="relevance",
            question="Does the clip match a happy celebration?",
            levels=[],
        ),
    ]


def test_giphy_store_clip_raises_without_transport_call() -> None:
    calls: list[dict[str, Any]] = []

    def transport(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        calls.append({"url": url, "payload": payload})
        return {"answers": {}, "jev_call_id": "should-not-happen"}

    clip = _local_clip(store_id="giphy_native", clip_id="g-1")
    with pytest.raises(StorePermissionError):
        score_clip_still_gate(
            clip,
            _sample_rubrics(),
            image_bytes=_make_png_bytes(),
            transport=transport,
        )
    assert calls == []


def test_can_ai_infer_false_metadata_raises_without_transport_call() -> None:
    calls: list[Any] = []

    def transport(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        calls.append(url)
        return {"answers": {}}

    clip = _local_clip(metadata={"can_ai_infer": False})
    with pytest.raises(StorePermissionError):
        score_clip_still_gate(
            clip,
            _sample_rubrics(),
            image_bytes=_make_png_bytes(),
            transport=transport,
        )
    assert calls == []


def test_store_permissions_fail_closed() -> None:
    forbidden_store = SimpleNamespace(
        store_id="custom_store",
        permissions=StorePermissions(
            can_index=True,
            can_reorder=False,
            can_mix=False,
            can_ai_infer=False,
            requires_attribution=True,
            privacy_class="external",
        ),
    )
    clip = _local_clip()
    with pytest.raises(StorePermissionError):
        assert_clip_ai_allowed(clip, store=forbidden_store)


def test_rubrics_to_still_questions_primitives() -> None:
    questions = rubrics_to_still_questions(_sample_rubrics())
    assert len(questions) == 2
    assert questions[0].id == "energy"
    assert questions[0].primitive == "choice"
    assert questions[0].options == ["low", "medium", "high"]
    assert questions[1].id == "relevance"
    assert questions[1].primitive == "score"
    assert questions[1].options is None


def test_injectable_transport_returns_jev_scores_and_call_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JEV_API_KEY", "test-key-not-real")
    seen_models: list[str] = []

    def transport(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        seen_models.append(payload["model"])
        return {
            "jev_call_id": "jev-call-abc123",
            "answers": {
                "energy": {"probabilities": {"low": 0.1, "medium": 0.2, "high": 0.7}},
                "relevance": {"score": 0.9},
            },
        }

    result = score_clip_still_gate(
        _local_clip(),
        _sample_rubrics(),
        image_bytes=_make_png_bytes(),
        query_text="happy clap",
        transport=transport,
    )
    assert isinstance(result, StillGateScore)
    assert result.mode == "jev_still_gate"
    assert result.jev_call_id == "jev-call-abc123"
    assert seen_models == ["jev-1.16.0"]
    assert result.rubric_scores["energy"] == pytest.approx(0.8)
    assert result.rubric_scores["relevance"] == pytest.approx(0.9)
    assert result.score == pytest.approx(0.85)


def test_offline_returns_deterministic_metadata_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    clip = _local_clip()
    rubrics = _sample_rubrics()

    first = score_clip_still_gate(clip, rubrics, offline=True, query_text="happy clap")
    second = score_clip_still_gate(clip, rubrics, offline=True, query_text="happy clap")

    assert first.mode == "metadata_only"
    assert first.jev_call_id is None
    assert 0.0 <= first.score <= 1.0
    assert first == second


def test_intelligence_unavailable_falls_back_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JEV_API_KEY", raising=False)

    def transport(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        raise AssertionError("transport must not be called when JEV_API_KEY is missing")

    result = score_clip_still_gate(
        _local_clip(),
        _sample_rubrics(),
        image_bytes=_make_png_bytes(),
        query_text="happy clap",
        transport=transport,
    )
    assert result.mode == "metadata_only_fallback"
    assert 0.0 <= result.score <= 1.0


def test_normalize_image_for_jev_wide_contact_strip() -> None:
    wide_png = _make_png_bytes(width=1400, height=280)
    norm_bytes, norm_mime = _normalize_image_for_jev(wide_png, "image/png")

    assert norm_mime == "image/jpeg"
    with Image.open(io.BytesIO(norm_bytes)) as img:
        w, h = img.size
        assert max(w, h) <= 480
        assert min(w, h) >= 280
        assert img.format == "JPEG"


def test_runtime_error_degrades_to_metadata_only_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JEV_API_KEY", "test-key-not-real")

    def failing_transport(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        raise RuntimeError("HTTP 400: max_tokens_exceeded")

    result = score_clip_still_gate(
        _local_clip(),
        _sample_rubrics(),
        image_bytes=_make_png_bytes(width=1400, height=280),
        query_text="happy clap",
        transport=failing_transport,
    )
    assert result.mode == "metadata_only_fallback"
    assert result.jev_call_id is None
    assert "max_tokens_exceeded" in (result.reason or "")
    assert 0.0 <= result.score <= 1.0
