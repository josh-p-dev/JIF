from __future__ import annotations

import pytest

from jif.contracts import (
    ContractValidationError,
    validate_context_need,
    validate_context_slice,
    validate_search_plan,
    validate_turn,
)


def _valid_turn() -> dict:
    return {
        "kind": "jif.turn.v1",
        "session_id": "sess-001",
        "base_revision": 0,
        "text": "excited cat reaction",
        "privacy": "offline",
        "personalization": "off",
    }


def _valid_context_need() -> dict:
    return {
        "kind": "context.need.v1",
        "slot": "reaction_ranking",
        "mode": "optional",
        "purpose": "Rank local reaction clips",
        "decision": "Order candidate clips by user tone",
        "scopes": ["user.preferences"],
        "fields": ["tone"],
        "may_influence": ["local_ranking"],
        "processing": "local_only",
        "budget": {
            "max_nodes": 10,
            "max_depth": 2,
            "max_model_calls": 0,
            "max_tokens": 512,
            "deadline_ms": 200,
        },
    }


def _valid_signal() -> dict:
    return {
        "field": "tone",
        "value": "dry_humor",
        "basis": "declared",
        "source_ref": "local:prefs/1",
        "as_of": "2026-01-15T10:30:00Z",
        "qualifier": None,
    }


def _valid_context_slice() -> dict:
    return {
        "kind": "context.slice.v1",
        "slot": "reaction_ranking",
        "status": "ready",
        "signals": [_valid_signal()],
        "may_influence": ["local_ranking"],
        "processing": "local_only",
        "revision": "rev-1",
        "stop_reason": "sufficient",
    }


def _valid_search_plan() -> dict:
    return {
        "kind": "jif.plan.v1",
        "meaning": "Find an excited cat reaction clip",
        "preserve": ["subject"],
        "edits": [
            {
                "facet": "energy",
                "operation": "increase",
                "value": "high",
                "strength": "prefer",
            }
        ],
        "queries": [{"angle": "literal", "text": "excited cat"}],
        "rubrics": [
            {
                "facet": "energy",
                "question": "How energetic is the reaction?",
                "levels": ["low", "medium", "high"],
            }
        ],
        "clarify": None,
    }


def test_validate_turn_valid_and_invalid() -> None:
    turn = validate_turn(_valid_turn())
    assert turn.kind == "jif.turn.v1"
    assert turn.session_id == "sess-001"

    bad_turn = _valid_turn()
    bad_turn["privacy"] = "invalid_privacy"
    with pytest.raises(ContractValidationError):
        validate_turn(bad_turn)

    missing_required = _valid_turn()
    del missing_required["text"]
    with pytest.raises(ContractValidationError):
        validate_turn(missing_required)


def test_validate_context_need_valid_and_invalid() -> None:
    need = validate_context_need(_valid_context_need())
    assert need.kind == "context.need.v1"
    assert need.mode == "optional"

    bad_need = _valid_context_need()
    bad_need["scopes"] = []
    with pytest.raises(ContractValidationError):
        validate_context_need(bad_need)

    bad_budget = _valid_context_need()
    bad_budget["budget"]["max_nodes"] = 0
    with pytest.raises(ContractValidationError):
        validate_context_need(bad_budget)


def test_validate_context_slice_valid_and_invalid_datetime() -> None:
    valid = validate_context_slice(_valid_context_slice())
    assert valid.status == "ready"
    assert len(valid.signals) == 1

    bad_dt = _valid_context_slice()
    bad_dt["signals"][0]["as_of"] = "not-a-timestamp"
    with pytest.raises(ContractValidationError):
        validate_context_slice(bad_dt)


@pytest.mark.parametrize("status", ["empty", "denied", "unavailable", "stale"])
def test_context_slice_non_ready_status_rejects_signals(status: str) -> None:
    payload = _valid_context_slice()
    payload["status"] = status
    payload["signals"] = [_valid_signal()]
    with pytest.raises(ContractValidationError):
        validate_context_slice(payload)


def test_context_slice_ready_requires_at_least_one_signal() -> None:
    payload = _valid_context_slice()
    payload["status"] = "ready"
    payload["signals"] = []
    with pytest.raises(ContractValidationError):
        validate_context_slice(payload)


def test_validate_search_plan_valid_and_invalid() -> None:
    plan = validate_search_plan(_valid_search_plan())
    assert plan.kind == "jif.plan.v1"
    assert len(plan.queries) == 1

    bad_plan = _valid_search_plan()
    bad_plan["queries"] = []
    with pytest.raises(ContractValidationError):
        validate_search_plan(bad_plan)

    bad_rubric = _valid_search_plan()
    bad_rubric["rubrics"][0]["levels"] = ["only_one"]
    with pytest.raises(ContractValidationError):
        validate_search_plan(bad_rubric)
