"""Tests for scripts/build_showcase.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "build_showcase.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("build_showcase", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_showcase"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sample_inputs():
    first_proof = {
        "variants": {
            "A": {"precision_at_1": 0.42, "ndcg_at_5": 0.55, "mrr": 0.50, "latency_ms": 180.0},
            "B": {"precision_at_1": 0.61, "ndcg_at_5": 0.72, "mrr": 0.68, "latency_ms": 340.0},
            "C": {"precision_at_1": 0.78, "ndcg_at_5": 0.85, "mrr": 0.82, "latency_ms": 420.0},
        },
        "personalization": {
            "off": {"precision_at_1": 0.61, "ndcg_at_5": 0.72, "mrr": 0.68},
            "on": {"precision_at_1": 0.74, "ndcg_at_5": 0.81, "mrr": 0.79},
        },
        "provenance_samples": [
            {
                "query": "slow clap reaction",
                "title": "Orson Welles Slow Clap",
                "temporal_beat_verdict": "confirmed",
                "rubric_scores": {"intent": 0.94, "timing": 0.88},
                "attribution": "Wikimedia Commons (Public Domain)",
            }
        ],
    }
    scorecard = {
        "merged_prs": 12,
        "first_pass_ci_rate": 0.917,
        "prs_per_hr": 4.5,
        "model_lock_compliant": True,
    }
    overlay_receipt = {
        "verified": True,
        "summary": "Overlay verified live on Windows desktop.",
    }
    return first_proof, scorecard, overlay_receipt


def test_build_showcase_html_contains_core_sections_and_svg():
    mod = _load_module()
    first_proof, scorecard, overlay_receipt = _sample_inputs()
    html_doc = mod.build_showcase_html(first_proof, scorecard, overlay_receipt=overlay_receipt)

    assert "JIF — Find the GIF You Mean" in html_doc
    assert "<svg" in html_doc
    assert "Blind A vs B vs C" in html_doc
    assert "Personalization OFF vs ON" in html_doc
    assert "Why this?" in html_doc
    assert "Orson Welles Slow Clap" in html_doc
    assert "gemini-helium-low" in html_doc
    assert "COMPLIANT" in html_doc
    assert "VERIFIED" in html_doc
    assert "http://" not in html_doc
    assert "https://" not in html_doc


def test_build_showcase_xss_escaping():
    mod = _load_module()
    first_proof, scorecard, _ = _sample_inputs()
    first_proof["provenance_samples"][0]["query"] = '<script>alert("xss")</script>'
    first_proof["provenance_samples"][0]["title"] = '<img src=x onerror="bad()">'
    overlay = {"verified": True, "summary": "<script>evil()</script>"}

    html_doc = mod.build_showcase_html(first_proof, scorecard, overlay_receipt=overlay)
    assert "<script>" not in html_doc
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_doc
    assert "&lt;script&gt;evil()&lt;/script&gt;" in html_doc


def test_build_showcase_sanitizes_private_paths():
    mod = _load_module()
    first_proof, scorecard, _ = _sample_inputs()
    overlay = {
        "verified": True,
        "summary": (
            r"Captured at C:\Users\alice\shot.ghost-hands-capture.png "
            "and .ops/captures/live.png and /home/alice/secret.png"
        ),
    }

    html_doc = mod.build_showcase_html(first_proof, scorecard, overlay_receipt=overlay)
    md_doc = mod.build_showcase_markdown(first_proof, scorecard, overlay_receipt=overlay)

    for doc in (html_doc, md_doc):
        assert "alice" not in doc
        assert "ghost-hands-capture" not in doc
        assert ".ops/captures" not in doc
        assert "[redacted-path]" in doc


def test_build_showcase_markdown_contains_tables_and_kpis():
    mod = _load_module()
    first_proof, scorecard, overlay_receipt = _sample_inputs()
    md_doc = mod.build_showcase_markdown(first_proof, scorecard, overlay_receipt=overlay_receipt)

    assert "# JIF — Find the GIF You Mean" in md_doc
    assert "| A | 0.42 | 0.55 | 0.50 | 180.0 |" in md_doc
    assert "| ON | 0.74 | 0.81 | 0.79 |" in md_doc
    assert "**Merged PRs:** 12" in md_doc
    assert "**First-Pass CI Rate:** 91.7%" in md_doc
    assert "**Status:** VERIFIED" in md_doc


def test_cli_writes_html_and_markdown_outputs(tmp_path: Path):
    mod = _load_module()
    first_proof, scorecard, overlay_receipt = _sample_inputs()
    fp_path = tmp_path / "first_proof.json"
    sc_path = tmp_path / "scorecard.json"
    ov_path = tmp_path / "overlay.json"
    html_out = tmp_path / "out" / "showcase.html"
    md_out = tmp_path / "out" / "SHOWCASE.md"

    fp_path.write_text(json.dumps(first_proof), encoding="utf-8")
    sc_path.write_text(json.dumps(scorecard), encoding="utf-8")
    ov_path.write_text(json.dumps(overlay_receipt), encoding="utf-8")

    rc = mod.main(
        [
            "--first-proof",
            str(fp_path),
            "--scorecard",
            str(sc_path),
            "--overlay-receipt",
            str(ov_path),
            "--html-out",
            str(html_out),
            "--md-out",
            str(md_out),
        ]
    )
    assert rc == 0
    assert "JIF — Find the GIF You Mean" in html_out.read_text(encoding="utf-8")
    assert "# JIF — Find the GIF You Mean" in md_out.read_text(encoding="utf-8")


def test_no_fractalpus_imports_in_script():
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    assert "import fractalpus" not in source
    assert "from fractalpus" not in source
