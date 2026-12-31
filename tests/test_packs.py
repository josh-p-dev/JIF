from __future__ import annotations

from pathlib import Path

from jif.contracts import (
    ContextBudget,
    ContextNeed,
    ContextSignal,
    ContextSlice,
    JifTurn,
    Pin,
    validate_search_plan,
)
from jif.packs import (
    PACKS_DIR,
    CassetteStore,
    build_search_plan,
    list_jif_packs,
    run_context_descend,
    select_with_provenance,
    verify_all_jif_packs,
)


def test_all_jif_packs_pass_static_verification() -> None:
    packs = list_jif_packs()
    assert set(packs.keys()) == {"jif/plan", "jif/select", "jif/context-descend"}
    for path in packs.values():
        assert path.parent == PACKS_DIR
        assert path.is_file()

    result = verify_all_jif_packs()
    assert result["ok"] is True
    for pack_id, report in result["packs"].items():
        assert report.ok is True, f"{pack_id} failed static verification: {report}"


def test_build_search_plan_validates_with_angles_and_rubrics() -> None:
    turn = JifTurn(
        session_id="sess-pack-1",
        base_revision=0,
        text="happy cat dance",
        privacy="offline",
        personalization="off",
        pins=[Pin(clip_id="clip-1", facet="expression")],
        must=["cat"],
        prefer=["energetic"],
        avoid=["text_overlay"],
    )
    plan = build_search_plan(turn)
    validated = validate_search_plan(plan)

    angles = {q.angle for q in validated.queries}
    assert len(angles) >= 2
    assert "literal" in angles
    assert "emotion_cue" in angles
    assert "avoid_contrast" in angles

    rubric_facets = {r.facet for r in validated.rubrics}
    assert len(rubric_facets) >= 2
    assert "expression" in rubric_facets
    assert "timing_or_loop" in rubric_facets
    assert "text_overlay" in rubric_facets
    assert "expression" in validated.preserve


def test_cassette_record_and_replay_offline(tmp_path: Path) -> None:
    cassette_path = tmp_path / "plan.cassette.json"
    turn = JifTurn(
        session_id="sess-cassette",
        base_revision=1,
        text="mind blown",
        privacy="offline",
        personalization="off",
    )

    recorder = CassetteStore(cassette_path)
    recorded = build_search_plan(turn, cassette=recorder)
    assert cassette_path.is_file()

    replayer = CassetteStore(cassette_path)
    replayed = build_search_plan(turn, cassette=replayer)
    assert replayed.to_dict() == recorded.to_dict()


def test_run_context_descend_enforces_forbidden_and_local_only() -> None:
    budget = ContextBudget(
        max_nodes=4,
        max_depth=1,
        max_model_calls=0,
        max_tokens=256,
        deadline_ms=100,
    )
    called = False

    def _spy_provider(need: ContextNeed) -> ContextSlice:
        nonlocal called
        called = True
        return ContextSlice(
            slot=need.slot,
            status="ready",
            signals=[
                ContextSignal(
                    field="project",
                    value="vault_secret",
                    basis="observed",
                    source_ref="local:note/1",
                    as_of="2026-01-15T10:30:00Z",
                    qualifier=None,
                )
            ],
            may_influence=["local_ranking", "outbound_query"],
            processing="local_only",
            revision="1",
            stop_reason="sufficient",
        )

    forbidden_need = ContextNeed(
        slot="reaction_ranking",
        mode="forbidden",
        purpose="ranking",
        decision="rank",
        scopes=["local"],
        fields=["project"],
        may_influence=["local_ranking"],
        processing="local_only",
        budget=budget,
    )
    denied = run_context_descend(forbidden_need, provider=_spy_provider)
    assert called is False
    assert denied.status == "denied"
    assert denied.signals == []

    local_need = ContextNeed(
        slot="reaction_ranking",
        mode="optional",
        purpose="ranking",
        decision="rank",
        scopes=["local"],
        fields=["project"],
        may_influence=["local_ranking"],
        processing="local_only",
        budget=budget,
    )
    local_slice = run_context_descend(local_need, provider=_spy_provider)
    assert called is True
    assert local_slice.processing == "local_only"
    assert "outbound_query" not in local_slice.may_influence
    assert "local_ranking" in local_slice.may_influence


def test_select_with_provenance_filters_unmixable_and_attaches_why_this() -> None:
    turn = JifTurn(
        session_id="sess-select",
        base_revision=0,
        text="thumbs up",
        privacy="offline",
        personalization="off",
    )
    plan = build_search_plan(turn)
    clips = [
        {
            "clip_id": "1",
            "store_id": "local",
            "title": "Thumbs up",
            "tags": ["ok"],
            "can_mix": True,
        },
        {
            "clip_id": "2",
            "store_id": "giphy_native",
            "title": "Native only",
            "tags": ["ok"],
            "can_mix": False,
        },
    ]
    selected = select_with_provenance(clips, plan=plan, max_results=5)
    assert len(selected) == 1
    assert selected[0]["clip_id"] == "1"
    assert selected[0]["why_this"]["pack_id"] == "jif/select"
    assert selected[0]["why_this"]["store_id"] == "local"
