"""Pure-stdlib telemetry collector and model-lock auditor for the JIF Helium-Low experiment.

Zero third-party or external org-framework dependencies. Uses only Python stdlib.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

EXPECTED_L0_MODEL = "gemini-4-neon-high"
EXPECTED_CHILD_MODEL = "gemini-helium-low"
CHILD_MODEL_TIERS: tuple[str, ...] = (
    "l1",
    "l2",
    "l3",
    "l3_subagent",
    "worker",
    "subagent",
    "peer_sniper",
)

GH_PR_FIELDS = (
    "number,title,state,createdAt,mergedAt,additions,deletions,"
    "changedFiles,commits,statusCheckRollup,headRefName,labels"
)


@dataclass(frozen=True)
class ModelLockResult:
    """Structured result of auditing the repo-local model-lock config and shift cards."""

    compliant: bool
    violations: list[str]
    config_path: str
    l0_model: str
    child_models: dict[str, str]
    auto_transmission: Any
    min_gear: Any
    max_gear: Any
    auto_escalate_model: Any
    checked_shift_cards: int
    child_shift_cards: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "compliant": self.compliant,
            "violations": list(self.violations),
            "config_path": self.config_path,
            "l0_model": self.l0_model,
            "child_models": dict(self.child_models),
            "auto_transmission": self.auto_transmission,
            "min_gear": self.min_gear,
            "max_gear": self.max_gear,
            "auto_escalate_model": self.auto_escalate_model,
            "checked_shift_cards": self.checked_shift_cards,
            "child_shift_cards": self.child_shift_cards,
        }


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return None


def _is_check_green(check: dict[str, Any]) -> bool:
    conclusion = str(check.get("conclusion") or "").upper()
    status = str(check.get("status") or "").upper()
    state = str(check.get("state") or "").upper()
    if conclusion in {"SUCCESS", "NEUTRAL", "SKIPPED"}:
        return True
    if state in {"SUCCESS"}:
        return True
    if status == "COMPLETED" and conclusion == "":
        return True
    return False


def _is_check_failed(check: dict[str, Any]) -> bool:
    conclusion = str(check.get("conclusion") or "").upper()
    state = str(check.get("state") or "").upper()
    return conclusion in {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED"} or state in {
        "FAILURE",
        "ERROR",
    }


def _classify_retry_reason(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ("conflict", "rebase", "merge")):
        return "merge_conflict"
    lint_terms = ("ruff", "lint", "flake", "format", "mypy", "style", "e501", "f401")
    if any(k in lower for k in lint_terms):
        return "lint"
    if any(k in lower for k in ("pytest", "test", "assert", "failure", "regression", "unit")):
        return "test"
    if any(k in lower for k in ("ci", "workflow", "action", "check", "build", "pip")):
        return "ci"
    return "other"


def audit_model_lock(config_path: Path, shifts_dir: Path | None = None) -> dict[str, Any]:
    """Audit `.ops/fractalpus.json` and optional shift cards for strict Helium-Low lock."""
    violations: list[str] = []
    config_path = Path(config_path)

    if not config_path.is_file():
        return ModelLockResult(
            compliant=False,
            violations=[f"missing config file: {config_path}"],
            config_path=str(config_path),
            l0_model="",
            child_models={},
            auto_transmission=None,
            min_gear=None,
            max_gear=None,
            auto_escalate_model=None,
            checked_shift_cards=0,
            child_shift_cards=0,
        ).to_dict()

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return ModelLockResult(
            compliant=False,
            violations=[f"failed to parse config file {config_path}: {exc}"],
            config_path=str(config_path),
            l0_model="",
            child_models={},
            auto_transmission=None,
            min_gear=None,
            max_gear=None,
            auto_escalate_model=None,
            checked_shift_cards=0,
            child_shift_cards=0,
        ).to_dict()

    models = config.get("models") if isinstance(config.get("models"), dict) else {}
    l0_model = str(models.get("l0") or "")
    if l0_model != EXPECTED_L0_MODEL:
        violations.append(
            f"models.l0 is {l0_model!r}, expected {EXPECTED_L0_MODEL!r}"
        )

    child_models: dict[str, str] = {}
    for tier in CHILD_MODEL_TIERS:
        val = str(models.get(tier) or "")
        child_models[tier] = val
        if val != EXPECTED_CHILD_MODEL:
            violations.append(
                f"models.{tier} is {val!r}, expected {EXPECTED_CHILD_MODEL!r}"
            )

    gear_state = config.get("gear_state") if isinstance(config.get("gear_state"), dict) else {}
    auto_transmission = gear_state.get("auto_transmission")
    if auto_transmission is not False:
        violations.append(
            f"gear_state.auto_transmission is {auto_transmission!r}, expected False"
        )

    min_gear = gear_state.get("min_gear")
    if min_gear != "eco":
        violations.append(f"gear_state.min_gear is {min_gear!r}, expected 'eco'")

    max_gear = gear_state.get("max_gear")
    if max_gear != "eco":
        violations.append(f"gear_state.max_gear is {max_gear!r}, expected 'eco'")

    supervisor = config.get("supervisor") if isinstance(config.get("supervisor"), dict) else {}
    auto_escalate_model = supervisor.get("auto_escalate_model")
    if auto_escalate_model is not False:
        violations.append(
            f"supervisor.auto_escalate_model is {auto_escalate_model!r}, expected False"
        )

    checked_shift_cards = 0
    child_shift_cards = 0
    if shifts_dir is not None:
        shifts_path = Path(shifts_dir)
        if shifts_path.is_dir():
            for card_path in sorted(shifts_path.rglob("*.json")):
                checked_shift_cards += 1
                try:
                    card = json.loads(card_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(card, dict):
                    continue
                level = str(card.get("level") or "").strip().lower()
                if not level or level == "l0":
                    continue
                if "model" not in card:
                    continue
                child_shift_cards += 1
                recorded_model = str(card.get("model") or "")
                if recorded_model != EXPECTED_CHILD_MODEL:
                    violations.append(
                        f"shift card {card_path} ({level}) recorded model "
                        f"{recorded_model!r}, expected {EXPECTED_CHILD_MODEL!r}"
                    )

    return ModelLockResult(
        compliant=len(violations) == 0,
        violations=violations,
        config_path=str(config_path),
        l0_model=l0_model,
        child_models=child_models,
        auto_transmission=auto_transmission,
        min_gear=min_gear,
        max_gear=max_gear,
        auto_escalate_model=auto_escalate_model,
        checked_shift_cards=checked_shift_cards,
        child_shift_cards=child_shift_cards,
    ).to_dict()


def fetch_pr_telemetry(
    repo: str = "josh-p-dev/JIF",
    *,
    pr_data: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch PR telemetry via `gh pr list`, or return injected `pr_data` for tests."""
    if pr_data is not None:
        return list(pr_data)

    cmd = [
        "gh",
        "pr",
        "list",
        "--repo",
        repo,
        "--state",
        "all",
        "--limit",
        "100",
        "--json",
        GH_PR_FIELDS,
    ]
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
    parsed = json.loads(proc.stdout or "[]")
    if not isinstance(parsed, list):
        raise ValueError(f"Expected list from gh pr list, got {type(parsed).__name__}")
    return parsed


def compute_scorecard(
    prs: list[dict[str, Any]],
    model_lock_audit: dict[str, Any],
    *,
    min_pr_number: int = 2,
) -> dict[str, Any]:
    """Compute summary metrics, cycle times, failure taxonomy, and per-PR ledger."""
    filtered = [
        pr for pr in prs if int(pr.get("number") or 0) >= min_pr_number
    ]
    filtered.sort(key=lambda p: int(p.get("number") or 0))

    total_prs = len(filtered)
    merged_prs = 0
    open_prs = 0
    closed_unmerged_prs = 0
    first_pass_ci_green_count = 0
    total_additions = 0
    total_deletions = 0
    total_changed_files = 0
    total_commits = 0
    cycle_minutes: list[float] = []
    created_times: list[datetime] = []
    merged_times: list[datetime] = []

    failure_taxonomy: dict[str, int] = {
        "lint": 0,
        "test": 0,
        "ci": 0,
        "merge_conflict": 0,
        "other": 0,
    }
    pr_ledger: list[dict[str, Any]] = []

    for pr in filtered:
        number = int(pr.get("number") or 0)
        title = str(pr.get("title") or "")
        state = str(pr.get("state") or "").upper()
        head_ref = str(pr.get("headRefName") or "")
        additions = int(pr.get("additions") or 0)
        deletions = int(pr.get("deletions") or 0)
        changed_files = int(pr.get("changedFiles") or 0)
        commits = pr.get("commits") if isinstance(pr.get("commits"), list) else []
        commit_count = len(commits)
        checks = (
            pr.get("statusCheckRollup")
            if isinstance(pr.get("statusCheckRollup"), list)
            else []
        )

        total_additions += additions
        total_deletions += deletions
        total_changed_files += changed_files
        total_commits += commit_count

        if state == "MERGED":
            merged_prs += 1
        elif state == "OPEN":
            open_prs += 1
        else:
            closed_unmerged_prs += 1

        created_dt = _parse_iso_datetime(pr.get("createdAt"))
        merged_dt = _parse_iso_datetime(pr.get("mergedAt"))
        if created_dt is not None:
            created_times.append(created_dt)
        if merged_dt is not None:
            merged_times.append(merged_dt)

        cycle_min: float | None = None
        if created_dt is not None and merged_dt is not None:
            delta_min = (merged_dt - created_dt).total_seconds() / 60.0
            if delta_min >= 0:
                cycle_min = round(delta_min, 2)
                cycle_minutes.append(cycle_min)

        has_failed_check = any(_is_check_failed(c) for c in checks if isinstance(c, dict))
        checks_all_green = (
            len(checks) > 0 and all(_is_check_green(c) for c in checks if isinstance(c, dict))
        )
        is_first_pass = (commit_count <= 1 and not has_failed_check) or (
            commit_count <= 1 and checks_all_green
        )
        if is_first_pass:
            first_pass_ci_green_count += 1
        else:
            # Classify retry reasons from subsequent commit messages or failed check names.
            reason_found = False
            for commit in commits[1:]:
                if not isinstance(commit, dict):
                    continue
                msg = " ".join(
                    filter(
                        None,
                        [
                            str(commit.get("messageHeadline") or ""),
                            str(commit.get("messageBody") or ""),
                            str(commit.get("message") or ""),
                        ],
                    )
                )
                if msg.strip():
                    bucket = _classify_retry_reason(msg)
                    failure_taxonomy[bucket] = failure_taxonomy.get(bucket, 0) + 1
                    reason_found = True
            for check in checks:
                if isinstance(check, dict) and _is_check_failed(check):
                    name = str(check.get("name") or check.get("context") or "")
                    bucket = _classify_retry_reason(name)
                    failure_taxonomy[bucket] = failure_taxonomy.get(bucket, 0) + 1
                    reason_found = True
            if not reason_found:
                failure_taxonomy["other"] += 1

        pr_ledger.append(
            {
                "number": number,
                "title": title,
                "state": state,
                "head_ref": head_ref,
                "commits": commit_count,
                "additions": additions,
                "deletions": deletions,
                "changed_files": changed_files,
                "cycle_minutes": cycle_min,
                "first_pass_green": is_first_pass,
            }
        )

    first_pass_ci_green_rate = (
        round(first_pass_ci_green_count / total_prs, 4) if total_prs > 0 else 0.0
    )
    avg_commits_per_pr = (
        round(total_commits / total_prs, 2) if total_prs > 0 else 0.0
    )
    median_cycle_minutes = (
        round(statistics.median(cycle_minutes), 2) if cycle_minutes else 0.0
    )

    prs_per_hour = 0.0
    if merged_prs > 0 and created_times:
        end_candidates = merged_times if merged_times else created_times
        span_hours = (max(end_candidates) - min(created_times)).total_seconds() / 3600.0
        if span_hours > 0:
            prs_per_hour = round(merged_prs / span_hours, 2)

    return {
        "min_pr_number": min_pr_number,
        "total_prs": total_prs,
        "merged_prs": merged_prs,
        "open_prs": open_prs,
        "closed_unmerged_prs": closed_unmerged_prs,
        "first_pass_ci_green_count": first_pass_ci_green_count,
        "first_pass_ci_green_rate": first_pass_ci_green_rate,
        "total_additions": total_additions,
        "total_deletions": total_deletions,
        "total_changed_files": total_changed_files,
        "total_commits": total_commits,
        "avg_commits_per_pr": avg_commits_per_pr,
        "median_cycle_minutes": median_cycle_minutes,
        "prs_per_hour": prs_per_hour,
        "failure_taxonomy": failure_taxonomy,
        "model_lock_compliant": bool(model_lock_audit.get("compliant", False)),
        "model_lock_violations": list(model_lock_audit.get("violations") or []),
        "model_lock_audit": model_lock_audit,
        "pr_ledger": pr_ledger,
    }


def render_markdown_scorecard(scorecard: dict[str, Any]) -> str:
    """Render a clean, high-SNR Markdown report from a computed scorecard."""
    rate_pct = float(scorecard.get("first_pass_ci_green_rate") or 0.0) * 100.0
    compliant = bool(scorecard.get("model_lock_compliant", False))
    lock_badge = "PASS" if compliant else "FAIL"
    audit = scorecard.get("model_lock_audit") or {}
    violations = scorecard.get("model_lock_violations") or []
    taxonomy = scorecard.get("failure_taxonomy") or {}
    ledger = scorecard.get("pr_ledger") or []

    min_pr = scorecard.get("min_pr_number", 2)
    total_prs = scorecard.get("total_prs", 0)
    merged_prs = scorecard.get("merged_prs", 0)
    open_prs = scorecard.get("open_prs", 0)
    closed_unmerged = scorecard.get("closed_unmerged_prs", 0)
    fp_count = scorecard.get("first_pass_ci_green_count", 0)
    total_commits = scorecard.get("total_commits", 0)
    avg_commits = float(scorecard.get("avg_commits_per_pr", 0.0))
    total_add = scorecard.get("total_additions", 0)
    total_del = scorecard.get("total_deletions", 0)
    total_files = scorecard.get("total_changed_files", 0)
    median_cycle = float(scorecard.get("median_cycle_minutes", 0.0))
    prs_per_hr = float(scorecard.get("prs_per_hour", 0.0))
    top_retry = (
        max(taxonomy, key=lambda k: taxonomy[k])
        if taxonomy and any(taxonomy.values())
        else "none"
    )
    min_gear = audit.get("min_gear")
    max_gear = audit.get("max_gear")
    checked_cards = audit.get("checked_shift_cards", 0)
    child_cards = audit.get("child_shift_cards", 0)

    lines: list[str] = [
        "# JIF Helium-Low Controlled Experiment Scorecard",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total PRs (>= #{min_pr}) | {total_prs} |",
        f"| Merged / Open / Closed (unmerged) | {merged_prs} / {open_prs} / {closed_unmerged} |",
        f"| First-Pass CI Green | {fp_count} / {total_prs} ({rate_pct:.1f}%) |",
        f"| Total Commits (avg / PR) | {total_commits} ({avg_commits:.2f}) |",
        f"| Diff Volume (+ / - / files) | +{total_add} / -{total_del} / {total_files} |",
        f"| Median Cycle Time (min) | {median_cycle:.2f} |",
        f"| Throughput (PRs / hour) | {prs_per_hr:.2f} |",
        f"| Model-Lock Audit | **{lock_badge}** ({len(violations)} violations) |",
        "",
        "## Model-Lock Audit",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Config Path | `{audit.get('config_path', '')}` |",
        f"| `models.l0` | `{audit.get('l0_model', '')}` |",
    ]

    child_models = audit.get("child_models") or {}
    for tier, model in child_models.items():
        lines.append(f"| `models.{tier}` | `{model}` |")

    lines.extend(
        [
            f"| `gear_state.auto_transmission` | `{audit.get('auto_transmission')}` |",
            f"| `gear_state.min_gear` / `max_gear` | `{min_gear}` / `{max_gear}` |",
            f"| `supervisor.auto_escalate_model` | `{audit.get('auto_escalate_model')}` |",
            f"| Shift Cards Checked (child) | {checked_cards} ({child_cards}) |",
            "",
        ]
    )

    if violations:
        lines.append("### Violations")
        lines.append("")
        for v in violations:
            lines.append(f"- {v}")
        lines.append("")

    lines.extend(
        [
            "## Failure Taxonomy (Retries & Failed Checks)",
            "",
            "| Category | Count |",
            "| --- | --- |",
        ]
    )
    for category, count in taxonomy.items():
        lines.append(f"| {category} | {count} |")

    lines.extend(
        [
            "",
            "## Per-PR Ledger",
            "",
            "| PR | State | Branch | Commits | + / - | Files | Cycle (min) "
            "| First-Pass Green | Title |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in ledger:
        cycle_str = f"{row['cycle_minutes']:.2f}" if row.get("cycle_minutes") is not None else "-"
        fp_str = "yes" if row.get("first_pass_green") else "no"
        title = str(row.get("title") or "").replace("|", "\\|")
        lines.append(
            f"| #{row['number']} | {row['state']} | `{row['head_ref']}` | "
            f"{row['commits']} | +{row['additions']}/-{row['deletions']} | "
            f"{row['changed_files']} | {cycle_str} | {fp_str} | {title} |"
        )

    lines.extend(
        [
            "",
            "## RSI Architectural Findings",
            "",
            f"- **Reliability:** First-pass CI green rate is **{rate_pct:.1f}%** "
            f"across {total_prs} PRs.",
            f"- **Velocity:** Median cycle time is **{median_cycle:.2f} min** "
            f"at **{prs_per_hr:.2f} PRs/hour**.",
            f"- **Top Retry Signal:** `{top_retry}`.",
            f"- **Experiment Integrity:** Model lock is **{lock_badge}** "
            f"with {len(violations)} recorded violations.",
            "",
        ]
    )

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect JIF Helium-Low PR telemetry and audit model-lock compliance."
    )
    parser.add_argument("--repo", default="josh-p-dev/JIF", help="GitHub repo (owner/name).")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(".ops/fractalpus.json"),
        help="Path to repo-local fractalpus.json config.",
    )
    parser.add_argument(
        "--shifts-dir",
        type=Path,
        default=Path(".ops/shifts"),
        help="Path to .ops/shifts directory containing shift cards.",
    )
    parser.add_argument(
        "--min-pr",
        type=int,
        default=2,
        help="Minimum PR number to include in the scorecard.",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path.")
    parser.add_argument("--md-out", type=Path, default=None, help="Optional Markdown output path.")
    args = parser.parse_args(argv)

    audit = audit_model_lock(args.config, shifts_dir=args.shifts_dir)
    prs = fetch_pr_telemetry(repo=args.repo)
    scorecard = compute_scorecard(prs, audit, min_pr_number=args.min_pr)
    markdown = render_markdown_scorecard(scorecard)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")

    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(markdown, encoding="utf-8")

    if args.json_out is None and args.md_out is None:
        print(markdown)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
