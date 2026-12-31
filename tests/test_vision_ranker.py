"""Tests for VisionRanker and jif.vision public exports."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

import jif.vision as vision_pkg
from jif.contracts import ContextSignal, ContextSlice, SearchPlan, VisualRubric
from jif.stores.base import ReactionClip, StorePermissionError
from jif.vision.ranker import ClipProvenance, RankedClip, VisionRanker


def _make_animated_gif(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    frames: list[Image.Image] = []
    for idx, color in enumerate(colors):
        img = Image.new("RGB", (120, 120), color)
        draw = ImageDraw.Draw(img)
        draw.rectangle((10 + idx * 10, 10, 50 + idx * 10, 50), fill=(255, 255, 255))
        frames.append(img)
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=120,
        loop=0,
    )
    return path


def _make_plan(
    *,
    meaning: str = "reaction",
    rubrics: list[VisualRubric] | None = None,
) -> SearchPlan:
    return SearchPlan(
        meaning=meaning,
        preserve=[],
        edits=[],
        queries=[],
        rubrics=rubrics
        or [
            VisualRubric(
                facet="expression",
                question="Does the reaction match?",
                levels=["no", "partial", "strong"],
            )
        ],
    )


def _make_clip(
    clip_id: str,
    *,
    store_id: str = "local_vault",
    url_or_path: str = "",
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
    metadata: dict | None = None,
) -> ReactionClip:
    return ReactionClip(
        clip_id=clip_id,
        store_id=store_id,
        title=title,
        url_or_path=url_or_path,
        description=description,
        tags=tuple(tags or ()),
        metadata=dict(metadata or {}),
    )


def test_public_exports_present() -> None:
    for name in (
        "ClipProvenance",
        "ContactStripArtifact",
        "RankedClip",
        "StillGateScore",
        "TemporalJudgment",
        "VisionRanker",
        "assert_clip_ai_allowed",
        "build_contact_strip",
        "default_openrouter_video_backend",
        "extract_animation_frames",
        "judge_clip_temporal",
        "needs_temporal_judge",
        "rubrics_to_still_questions",
        "score_clip_still_gate",
        "select_keyframe_indices",
    ):
        assert hasattr(vision_pkg, name), f"Missing export: {name}"


def test_fail_closed_giphy_and_can_ai_infer_false(tmp_path: Path) -> None:
    gif = _make_animated_gif(tmp_path / "ok.gif", [(10, 20, 30), (40, 50, 60)])
    called = False

    def _still_transport(*args, **kwargs):
        nonlocal called
        called = True
        return {}

    ranker = VisionRanker(still_transport=_still_transport)
    plan = _make_plan()

    giphy_clip = _make_clip("g1", store_id="giphy_native", url_or_path=str(gif), title="nope")
    with pytest.raises(StorePermissionError):
        ranker.rank([giphy_clip], plan=plan)
    assert not called

    disallowed_clip = _make_clip(
        "d1",
        store_id="local_vault",
        url_or_path=str(gif),
        title="nope",
        metadata={"can_ai_infer": False},
    )
    with pytest.raises(StorePermissionError):
        ranker.rank([disallowed_clip], plan=plan)
    assert not called


def test_fusion_ranking_reorders_with_contact_strip_and_video_judge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("JEV_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    gif_first = _make_animated_gif(tmp_path / "first.gif", [(200, 10, 10), (100, 10, 10)])
    gif_second = _make_animated_gif(tmp_path / "second.gif", [(10, 200, 10), (10, 100, 200)])

    clips = [
        _make_clip(
            "clip_recall_1",
            url_or_path=str(gif_first),
            title="first clip",
            metadata={"license": "CC0", "attribution": "Alice"},
        ),
        _make_clip(
            "clip_recall_2",
            url_or_path=str(gif_second),
            title="second clip",
            metadata={"license": "MIT", "attribution": "Bob"},
        ),
    ]

    still_calls = 0

    def _still_transport(*args, **kwargs):
        nonlocal still_calls
        still_calls += 1
        score = 0.1 if still_calls == 1 else 0.95
        return {
            "jev_call_id": f"jev-{still_calls}",
            "answers": {"expression": {"score": score}},
        }

    video_calls = 0

    def _video_transport(*args, **kwargs):
        nonlocal video_calls
        video_calls += 1
        verdict = "weak" if video_calls == 2 else "strong"
        return {"choices": [{"message": {"content": verdict}}]}

    plan = _make_plan(meaning="slow nod then smile")
    ranker = VisionRanker(
        top_k_temporal=2,
        still_transport=_still_transport,
        video_transport=_video_transport,
    )

    ranked = ranker.rank(clips, plan=plan, query="slow nod then smile")
    assert [r.clip.clip_id for r in ranked] == ["clip_recall_2", "clip_recall_1"]
    assert still_calls == 2
    assert video_calls == 2

    top = ranked[0]
    assert isinstance(top, RankedClip)
    assert isinstance(top.provenance, ClipProvenance)
    prov = top.provenance.to_dict()
    assert prov["scoring_mode"] == "jev_still_gate+live"
    assert prov["still_gate_score"] == pytest.approx(0.95)
    assert prov["temporal_score"] == pytest.approx(1.0)
    assert prov["license"] == "MIT"
    assert prov["attribution"] == "Bob"
    assert "Why this?" in prov["explanation"]


def test_offline_metadata_only_uses_zero_sockets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def _deny_socket(*args, **kwargs):
        raise AssertionError("Socket access is forbidden in offline mode")

    monkeypatch.setattr(socket, "create_connection", _deny_socket)
    gif = _make_animated_gif(tmp_path / "offline.gif", [(0, 0, 0), (255, 255, 255)])
    clips = [
        _make_clip("c_miss", url_or_path=str(gif), title="unrelated toaster"),
        _make_clip("c_hit", url_or_path=str(gif), title="shocked face reaction", tags=["shocked"]),
    ]
    plan = _make_plan(
        meaning="shocked reaction",
        rubrics=[
            VisualRubric(
                facet="expression",
                question="Is it a shocked face reaction?",
                levels=["no", "yes"],
            )
        ],
    )
    ranker = VisionRanker()
    ranked = ranker.rank(clips, plan=plan, query="shocked reaction", offline=True)
    assert ranked[0].clip.clip_id == "c_hit"
    assert ranked[0].provenance.scoring_mode == "metadata_only"


def test_local_ranking_boost_and_provenance() -> None:
    clips = [
        _make_clip("plain", title="reaction clip"),
        _make_clip("fav", title="sarcastic slow clap", tags=["sarcastic", "clap"]),
    ]
    context = ContextSlice(
        slot="style",
        status="ok",
        signals=[
            ContextSignal(
                field="tone",
                value="sarcastic clap",
                basis="observed",
                source_ref="local_vault",
                as_of="2026-12-31T00:00:00Z",
            )
        ],
        may_influence=["local_ranking"],
        processing="local_only",
        revision="r1",
        stop_reason="done",
    )
    plan = _make_plan(meaning="reaction")
    ranker = VisionRanker(recall_weight=0.0, local_weight=0.5)
    ranked = ranker.rank(clips, plan=plan, context_slice=context, offline=True)

    assert ranked[0].clip.clip_id == "fav"
    assert ranked[0].provenance.local_boost > 0.0
    assert "local_boost=" in ranked[0].provenance.explanation
    assert "Why this?" in ranked[0].provenance.to_dict()["explanation"]
