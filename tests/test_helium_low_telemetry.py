"""Unit tests for scripts/helium_low_telemetry.py."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.helium_low_telemetry import (  # noqa: E402
    CHILD_MODEL_TIERS,
    EXPECTED_CHILD_MODEL,
    EXPECTED_L0_MODEL,
    audit_model_lock,
    compute_scorecard,
    fetch_pr_telemetry,
    render_markdown_scorecard,
)


def _compliant_config() -> dict:
    models = {"l0": EXPECTED_L0_MODEL}
    for tier in CHILD_MODEL_TIERS:
        models[tier] = EXPECTED_CHILD_MODEL
    return {
        "models": models,
        "gear_state": {
            "auto_transmission": False,
            "min_gear": "eco",
            "max_gear": "eco",
        },
        "supervisor": {
            "auto_escalate_model": False,
        },
    }


def test_zero_fractalpus_imports() -> None:
    script_path = REPO_ROOT / "scripts" / "helium_low_telemetry.py"
    tree = ast.parse(script_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "fractalpus" not in alias.name.lower()
        elif isinstance(node, ast.ImportFrom):
            assert node.module is None or "fractalpus" not in node.module.lower()


def test_audit_model_lock_compliant(tmp_path: Path) -> None:
    cfg = tmp_path / "fractalpus.json"
    cfg.write_text(json.dumps(_compliant_config()), encoding="utf-8")

    shifts = tmp_path / "shifts"
    (shifts / "l2_a").mkdir(parents=True)
    (shifts / "l2_a" / "pcp_card.json").write_text(
        json.dumps({"level": "L2", "model": EXPECTED_CHILD_MODEL}), encoding="utf-8"
    )
    (shifts / "l0_root").mkdir(parents=True)
    (shifts / "l0_root" / "pcp_card.json").write_text(
        json.dumps({"level": "L0", "model": EXPECTED_L0_MODEL}), encoding="utf-8"
    )

    result = audit_model_lock(cfg, shifts_dir=shifts)
    assert result["compliant"] is True
    assert result["violations"] == []
    assert result["checked_shift_cards"] == 2
    assert result["child_shift_cards"] == 1


def test_audit_model_lock_violations(tmp_path: Path) -> None:
    data = _compliant_config()
    data["models"]["l0"] = "gemini-4-neon-xhigh"
    data["models"]["l2"] = "gemini-helium-medium"
    data["gear_state"]["auto_transmission"] = True
    data["gear_state"]["max_gear"] = "cruise"
    data["supervisor"]["auto_escalate_model"] = True

    cfg = tmp_path / "fractalpus.json"
    cfg.write_text(json.dumps(data), encoding="utf-8")

    shifts = tmp_path / "shifts"
    (shifts / "bad_l3").mkdir(parents=True)
    (shifts / "bad_l3" / "pcp_card.json").write_text(
        json.dumps({"level": "L3", "model": "gemini-helium-high"}), encoding="utf-8"
    )

    result = audit_model_lock(cfg, shifts_dir=shifts)
    assert result["compliant"] is False
    assert len(result["violations"]) == 6
    assert any("models.l0" in v for v in result["violations"])
    assert any("models.l2" in v for v in result["violations"])
    assert any("auto_transmission" in v for v in result["violations"])
    assert any("max_gear" in v for v in result["violations"])
    assert any("auto_escalate_model" in v for v in result["violations"])
    assert any("bad_l3" in v for v in result["violations"])


def test_compute_scorecard_and_render() -> None:
    sample_prs = [
        {
            "number": 1,
            "title": "Ignored bootstrap PR",
            "state": "MERGED",
            "createdAt": "2026-12-31T00:00:00Z",
            "mergedAt": "2026-12-31T00:10:00Z",
            "additions": 100,
            "deletions": 0,
            "changedFiles": 5,
            "commits": [{"messageHeadline": "init"}],
            "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}],
            "headRefName": "init",
        },
        {
            "number": 2,
            "title": "feat: add telemetry",
            "state": "MERGED",
            "createdAt": "2026-12-31T01:00:00Z",
            "mergedAt": "2026-12-31T01:30:00Z",
            "additions": 200,
            "deletions": 10,
            "changedFiles": 2,
            "commits": [{"messageHeadline": "feat: add telemetry"}],
            "statusCheckRollup": [{"name": "pytest", "conclusion": "SUCCESS"}],
            "headRefName": "feat/telemetry",
        },
        {
            "number": 3,
            "title": "fix: ui player",
            "state": "MERGED",
            "createdAt": "2026-12-31T01:30:00Z",
            "mergedAt": "2026-12-31T02:00:00Z",
            "additions": 50,
            "deletions": 20,
            "changedFiles": 3,
            "commits": [
                {"messageHeadline": "feat: ui player"},
                {"messageHeadline": "fix: ruff lint E501"},
            ],
            "statusCheckRollup": [{"name": "lint", "conclusion": "FAILURE"}],
            "headRefName": "fix/ui-player",
        },
        {
            "number": 4,
            "title": "wip: docs",
            "state": "OPEN",
            "createdAt": "2026-12-31T02:00:00Z",
            "mergedAt": None,
            "additions": 30,
            "deletions": 5,
            "changedFiles": 1,
            "commits": [{"messageHeadline": "docs: draft"}],
            "statusCheckRollup": [],
            "headRefName": "docs/draft",
        },
    ]

    injected = fetch_pr_telemetry(pr_data=sample_prs)
    audit = {
        "compliant": True,
        "violations": [],
        "config_path": ".ops/fractalpus.json",
        "l0_model": EXPECTED_L0_MODEL,
        "child_models": {t: EXPECTED_CHILD_MODEL for t in CHILD_MODEL_TIERS},
        "auto_transmission": False,
        "min_gear": "eco",
        "max_gear": "eco",
        "auto_escalate_model": False,
        "checked_shift_cards": 1,
        "child_shift_cards": 1,
    }

    scorecard = compute_scorecard(injected, audit, min_pr_number=2)
    assert scorecard["total_prs"] == 3
    assert scorecard["merged_prs"] == 2
    assert scorecard["open_prs"] == 1
    assert scorecard["closed_unmerged_prs"] == 0
    assert scorecard["first_pass_ci_green_count"] == 2
    assert scorecard["first_pass_ci_green_rate"] == round(2 / 3, 4)
    assert scorecard["total_additions"] == 280
    assert scorecard["total_deletions"] == 35
    assert scorecard["total_changed_files"] == 6
    assert scorecard["total_commits"] == 4
    assert scorecard["avg_commits_per_pr"] == round(4 / 3, 2)
    assert scorecard["median_cycle_minutes"] == 30.0
    assert scorecard["prs_per_hour"] == 2.0
    assert scorecard["failure_taxonomy"]["lint"] >= 1
    assert scorecard["model_lock_compliant"] is True

    md = render_markdown_scorecard(scorecard)
    assert "# JIF Helium-Low Controlled Experiment Scorecard" in md
    assert "## Summary" in md
    assert "## Model-Lock Audit" in md
    assert "## Per-PR Ledger" in md
    assert "## RSI Architectural Findings" in md
    assert "#2" in md
    assert "#3" in md
    assert "#4" in md
    assert "**PASS**" in md
