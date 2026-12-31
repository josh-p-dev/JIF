"""Offline end-to-end tests for the E4.2 blind A/B/C First Proof benchmark harness."""

from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

import pytest

from eval.run_first_proof import main


def test_first_proof_offline_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("Network access attempted during --offline benchmark run")

    monkeypatch.setattr(socket, "create_connection", _no_network)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)

    corpus_dir = tmp_path / "corpus"
    json_out = tmp_path / "results" / "first_proof.json"
    md_out = tmp_path / "docs" / "FIRST_PROOF_REPORT.md"

    rc = main(
        [
            "--corpus-dir",
            str(corpus_dir),
            "--synthetic",
            "--offline",
            "--limit-queries",
            "4",
            "--json-out",
            str(json_out),
            "--md-out",
            str(md_out),
        ]
    )
    assert rc == 0
    assert json_out.is_file()
    assert md_out.is_file()

    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["mode"] == "offline_synthetic"
    assert report["query_count"] == 4
    assert report["model_calls"] == {"jev_calls": 0, "video_judge_calls": 0}

    arms = report["arms"]
    for personalization in ("off", "on"):
        for arm in ("A", "B", "C"):
            entry = arms[f"arm_{arm}_personalization_{personalization}"]
            assert 0.0 <= entry["precision_at_1"] <= 1.0
            assert 0.0 <= entry["ndcg_at_5"] <= 1.0
            assert 0.0 <= entry["mrr"] <= 1.0
            assert entry["p50_latency_ms"] >= 0.0
            assert entry["p95_latency_ms"] >= entry["p50_latency_ms"]

        pairwise = arms[f"blind_pairwise_personalization_{personalization}"]
        for key in ("A_vs_B", "A_vs_C", "B_vs_C"):
            left, right = key.split("_vs_")
            match = pairwise[key]
            assert 0.0 <= match[f"{left}_win_rate"] <= 1.0
            assert 0.0 <= match[f"{right}_win_rate"] <= 1.0
            assert 0.0 <= match["tie_rate"] <= 1.0
            assert match["comparisons"] == 4

    md_text = md_out.read_text(encoding="utf-8")
    assert "JIF First Proof Benchmark Report" in md_text
    assert "offline_synthetic" in md_text
    assert "Blind Pairwise Win Rates" in md_text


def test_first_proof_no_fractalpus_imports() -> None:
    source = Path("eval/run_first_proof.py").read_text(encoding="utf-8").lower()
    assert "import fractalpus" not in source
    assert "from fractalpus" not in source
