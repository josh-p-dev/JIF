"""Build JIF's self-contained HTML showcase and Markdown report.

Pure Python standard library only. Zero external dependencies, zero CDNs,
strict XSS escaping, and strict sanitization of any private/local paths.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# Patterns matching private/local filesystem paths that must never leak into
# generated showcase artifacts.
_PRIVATE_PATH_PATTERNS = (
    re.compile(r"(?i)[a-z]:\\[^\s\"'<>]+"),
    re.compile(r"(?i)\.?\.ops[\\/][^\s\"'<>]*"),
    re.compile(r"(?i)[^\s\"'<>]*ghost-hands-capture[^\s\"'<>]*"),
    re.compile(r"(?i)/(?:home|Users|tmp|var|private)/[^\s\"'<>]+"),
)

_SERIES_COLORS = {
    "A": "#64748b",
    "B": "#38bdf8",
    "C": "#34d399",
}


def _sanitize_text(value: Any) -> str:
    """Convert any value to a string with private/local paths redacted."""
    text = "" if value is None else str(value)
    for pattern in _PRIVATE_PATH_PATTERNS:
        text = pattern.sub("[redacted-path]", text)
    return text


def _esc(value: Any) -> str:
    """Sanitize private paths and HTML-escape for safe inline embedding."""
    return html.escape(_sanitize_text(value), quote=True)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _render_bar_chart_svg(
    title: str,
    groups: Sequence[tuple[str, Sequence[tuple[str, float, str]]]],
    *,
    max_value: float = 1.0,
    unit: str = "",
    width: int = 680,
    height: int = 230,
) -> str:
    """Render an inline SVG grouped bar chart."""
    pad_left = 48
    pad_right = 20
    pad_top = 36
    pad_bottom = 44
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    safe_max = max(max_value, 1e-6)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{_esc(title)}" class="chart-svg">',
        f'<text x="{pad_left}" y="22" class="chart-title">{_esc(title)}</text>',
    ]

    # Grid lines
    for step in range(5):
        frac = step / 4.0
        y = pad_top + plot_h * (1.0 - frac)
        val = safe_max * frac
        label = f"{val:.0f}{unit}" if unit == "ms" else f"{val:.2f}"
        parts.append(
            f'<line x1="{pad_left}" y1="{y:.1f}" '
            f'x2="{width - pad_right}" y2="{y:.1f}" class="grid-line" />'
        )
        parts.append(
            f'<text x="{pad_left - 8}" y="{y + 4:.1f}" '
            f'text-anchor="end" class="axis-label">{_esc(label)}</text>'
        )

    n_groups = max(len(groups), 1)
    group_w = plot_w / n_groups
    for g_idx, (group_label, bars) in enumerate(groups):
        n_bars = max(len(bars), 1)
        inner_w = group_w * 0.72
        bar_w = max(inner_w / n_bars - 4, 6)
        group_start = pad_left + g_idx * group_w + (group_w - inner_w) / 2
        for b_idx, (bar_label, val, color) in enumerate(bars):
            clamped = max(0.0, min(val, safe_max))
            bar_h = (clamped / safe_max) * plot_h
            x = group_start + b_idx * (inner_w / n_bars)
            y = pad_top + plot_h - bar_h
            val_text = f"{val:.0f}{unit}" if unit == "ms" else f"{val:.2f}"
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
                f'height="{bar_h:.1f}" rx="4" fill="{_esc(color)}">'
                f"<title>{_esc(group_label)} { _esc(bar_label)}: {_esc(val_text)}</title>"
                f"</rect>"
            )
            parts.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{y - 5:.1f}" '
                f'text-anchor="middle" class="bar-value">{_esc(val_text)}</text>'
            )
        center_x = pad_left + g_idx * group_w + group_w / 2
        parts.append(
            f'<text x="{center_x:.1f}" y="{height - 18}" '
            f'text-anchor="middle" class="axis-label">{_esc(group_label)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def _extract_metrics(first_proof: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    """Extract A/B/C accuracy and latency metrics with safe defaults."""
    raw = first_proof.get("variants") or first_proof.get("arms") or {}
    out: dict[str, dict[str, float]] = {}
    for arm in ("A", "B", "C"):
        entry = raw.get(arm, {}) if isinstance(raw, Mapping) else {}
        if not isinstance(entry, Mapping):
            entry = {}
        out[arm] = {
            "precision_at_1": _as_float(entry.get("precision_at_1", entry.get("p_at_1", 0.0))),
            "ndcg_at_5": _as_float(entry.get("ndcg_at_5", 0.0)),
            "mrr": _as_float(entry.get("mrr", 0.0)),
            "latency_ms": _as_float(entry.get("latency_ms", entry.get("median_latency_ms", 0.0))),
        }
    return out


def _extract_personalization(first_proof: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    raw = first_proof.get("personalization") or {}
    out: dict[str, dict[str, float]] = {}
    for state in ("off", "on"):
        entry = raw.get(state, {}) if isinstance(raw, Mapping) else {}
        if not isinstance(entry, Mapping):
            entry = {}
        out[state] = {
            "precision_at_1": _as_float(entry.get("precision_at_1", 0.0)),
            "ndcg_at_5": _as_float(entry.get("ndcg_at_5", 0.0)),
            "mrr": _as_float(entry.get("mrr", 0.0)),
        }
    return out


def _render_provenance_cards(first_proof: Mapping[str, Any]) -> str:
    samples = first_proof.get("provenance_samples") or first_proof.get("samples") or []
    if not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)):
        samples = []
    if not samples:
        return '<p class="muted">No provenance cards attached yet.</p>'

    cards: list[str] = []
    for sample in samples:
        if not isinstance(sample, Mapping):
            continue
        query = _esc(sample.get("query", "Untitled query"))
        title = _esc(sample.get("title", "Selected clip"))
        attribution = _esc(sample.get("attribution", "Unknown source"))
        beat_verdict = _esc(sample.get("temporal_beat_verdict", sample.get("beat_verdict", "n/a")))
        rubric = sample.get("rubric_scores") or sample.get("rubric") or {}
        rubric_items = ""
        if isinstance(rubric, Mapping):
            rubric_items = "".join(
                f'<li><span>{_esc(k)}</span><strong>{_as_float(v):.2f}</strong></li>'
                for k, v in rubric.items()
            )
        cards.append(
            f'<article class="card provenance-card">'
            f'<div class="card-kicker">Query: {query}</div>'
            f"<h3>{title}</h3>"
            f'<p class="badge-inline">Temporal beat: {_esc(beat_verdict)}</p>'
            f'<ul class="rubric-list">{rubric_items}</ul>'
            f'<p class="attribution">Attribution: {attribution}</p>'
            f"</article>"
        )
    return "\n".join(cards) if cards else '<p class="muted">No provenance cards attached yet.</p>'


def _render_overlay_badge(overlay_receipt: Mapping[str, Any] | None) -> tuple[str, str]:
    if not overlay_receipt:
        return "PENDING", "Ghost Hands live Windows overlay verification pending."
    verified = bool(overlay_receipt.get("verified", False))
    status = "VERIFIED" if verified else "UNVERIFIED"
    summary = _sanitize_text(
        overlay_receipt.get("summary")
        or overlay_receipt.get("status_text")
        or ("Live Windows overlay verified via Ghost Hands." if verified else "Not yet verified.")
    )
    return status, summary


def build_showcase_html(
    first_proof: Mapping[str, Any],
    scorecard: Mapping[str, Any],
    *,
    overlay_receipt: Mapping[str, Any] | None = None,
) -> str:
    """Build a dark-mode, self-contained HTML showcase page."""
    metrics = _extract_metrics(first_proof)
    pers = _extract_personalization(first_proof)

    acc_groups = [
        (
            "Precision@1",
            [(a, metrics[a]["precision_at_1"], _SERIES_COLORS[a]) for a in ("A", "B", "C")],
        ),
        (
            "NDCG@5",
            [(a, metrics[a]["ndcg_at_5"], _SERIES_COLORS[a]) for a in ("A", "B", "C")],
        ),
        (
            "MRR",
            [(a, metrics[a]["mrr"], _SERIES_COLORS[a]) for a in ("A", "B", "C")],
        ),
    ]
    max_lat = max((metrics[a]["latency_ms"] for a in ("A", "B", "C")), default=100.0)
    lat_groups = [
        (
            "Latency (ms)",
            [(a, metrics[a]["latency_ms"], _SERIES_COLORS[a]) for a in ("A", "B", "C")],
        )
    ]
    pers_groups = [
        (
            label,
            [
                ("OFF", pers["off"][key], "#64748b"),
                ("ON", pers["on"][key], "#34d399"),
            ],
        )
        for label, key in (
            ("Precision@1", "precision_at_1"),
            ("NDCG@5", "ndcg_at_5"),
            ("MRR", "mrr"),
        )
    ]

    acc_svg = _render_bar_chart_svg("Blind A vs B vs C — Accuracy", acc_groups, max_value=1.0)
    lat_svg = _render_bar_chart_svg(
        "Blind A vs B vs C — Median Latency",
        lat_groups,
        max_value=max(max_lat * 1.15, 10.0),
        unit="ms",
        width=360,
    )
    pers_svg = _render_bar_chart_svg(
        "Personalization OFF vs ON",
        pers_groups,
        max_value=1.0,
    )

    merged_prs = _as_int(scorecard.get("merged_prs", 0))
    first_pass_rate = _as_float(scorecard.get("first_pass_ci_rate", 0.0))
    prs_per_hr = _as_float(scorecard.get("prs_per_hr", 0.0))
    model_lock_ok = bool(scorecard.get("model_lock_compliant", False))
    lock_label = "COMPLIANT" if model_lock_ok else "CHECK REQUIRED"
    lock_cls = "status-ok" if model_lock_ok else "status-warn"

    overlay_status, overlay_summary = _render_overlay_badge(overlay_receipt)
    overlay_cls = "status-ok" if overlay_status == "VERIFIED" else "status-warn"

    provenance_html = _render_provenance_cards(first_proof)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JIF — Find the GIF You Mean</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #0b1020;
    --panel: #131b31;
    --border: #263252;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --ok: #34d399;
    --warn: #fbbf24;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 32px 20px 64px; }}
  .hero {{
    padding: 36px 28px;
    background: linear-gradient(135deg, #131b31 0%, #102a43 100%);
    border: 1px solid var(--border);
    border-radius: 16px;
    margin-bottom: 24px;
  }}
  .hero h1 {{ margin: 0 0 8px; font-size: 2rem; letter-spacing: -0.02em; }}
  .hero p {{ margin: 0; color: var(--muted); }}
  .badges {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }}
  .status-pill {{
    display: inline-block;
    padding: 4px 12px;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 700;
    border: 1px solid var(--border);
    background: #0f172a;
  }}
  .status-ok {{ color: var(--ok); border-color: rgba(52, 211, 153, 0.45); }}
  .status-warn {{ color: var(--warn); border-color: rgba(251, 191, 36, 0.45); }}
  section {{ margin-top: 28px; }}
  h2 {{ margin: 0 0 14px; font-size: 1.25rem; }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 16px;
  }}
  .grid-4 {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 14px;
  }}
  .card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
  }}
  .chart-svg {{ width: 100%; height: auto; display: block; }}
  .chart-title {{ fill: var(--text); font-size: 14px; font-weight: 700; }}
  .grid-line {{ stroke: var(--border); stroke-width: 1; }}
  .axis-label {{ fill: var(--muted); font-size: 11px; }}
  .bar-value {{ fill: var(--text); font-size: 11px; font-weight: 600; }}
  .kpi-label {{ color: var(--muted); font-size: 0.82rem; }}
  .kpi-val {{ font-size: 1.6rem; font-weight: 800; margin-top: 4px; }}
  .provenance-card h3 {{ margin: 6px 0; font-size: 1.05rem; }}
  .card-kicker {{ color: var(--accent); font-size: 0.8rem; font-weight: 600; }}
  .badge-inline {{
    display: inline-block;
    margin: 4px 0 10px;
    font-size: 0.8rem;
    color: var(--ok);
  }}
  .rubric-list {{ list-style: none; padding: 0; margin: 0 0 10px; }}
  .rubric-list li {{
    display: flex;
    justify-content: space-between;
    font-size: 0.88rem;
    padding: 2px 0;
    border-bottom: 1px dashed var(--border);
  }}
  .attribution {{ margin: 0; color: var(--muted); font-size: 0.8rem; }}
  .muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <h1>JIF — Find the GIF You Mean</h1>
    <p>
      Modality-true blind A/B/C proof, rubric provenance cards, and
      empirical gemini-helium-low execution telemetry.
    </p>
    <div class="badges">
      <span class="status-pill {lock_cls}">Model Lock (gemini-helium-low): {_esc(lock_label)}</span>
      <span class="status-pill {overlay_cls}">Ghost Hands Overlay: {_esc(overlay_status)}</span>
    </div>
  </header>

  <section>
    <h2>Blind A vs B vs C Evaluation</h2>
    <div class="grid-2">
      <div class="card">{acc_svg}</div>
      <div class="card">{lat_svg}</div>
    </div>
  </section>

  <section>
    <h2>Personalization OFF vs ON</h2>
    <div class="card">{pers_svg}</div>
  </section>

  <section>
    <h2>Why this? — Modality-True Provenance</h2>
    <div class="grid-2">
      {provenance_html}
    </div>
  </section>

  <section>
    <h2>Empirical gemini-helium-low Army Scorecard</h2>
    <div class="grid-4">
      <div class="card">
        <div class="kpi-label">Merged PRs</div>
        <div class="kpi-val">{merged_prs}</div>
      </div>
      <div class="card">
        <div class="kpi-label">First-Pass CI Rate</div>
        <div class="kpi-val">{first_pass_rate * 100:.1f}%</div>
      </div>
      <div class="card">
        <div class="kpi-label">PRs / hr</div>
        <div class="kpi-val">{prs_per_hr:.2f}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Model-Lock Compliance</div>
        <div class="kpi-val">{_esc(lock_label)}</div>
      </div>
    </div>
  </section>

  <section>
    <h2>Ghost Hands Live Windows Overlay Verification</h2>
    <div class="card">
      <span class="status-pill {overlay_cls}">{_esc(overlay_status)}</span>
      <p class="muted" style="margin:10px 0 0;">{_esc(overlay_summary)}</p>
    </div>
  </section>
</div>
</body>
</html>
"""


def build_showcase_markdown(
    first_proof: Mapping[str, Any],
    scorecard: Mapping[str, Any],
    *,
    overlay_receipt: Mapping[str, Any] | None = None,
) -> str:
    """Build a Markdown showcase summary matching the HTML report."""
    metrics = _extract_metrics(first_proof)
    pers = _extract_personalization(first_proof)
    merged_prs = _as_int(scorecard.get("merged_prs", 0))
    first_pass_rate = _as_float(scorecard.get("first_pass_ci_rate", 0.0))
    prs_per_hr = _as_float(scorecard.get("prs_per_hr", 0.0))
    lock_ok = bool(scorecard.get("model_lock_compliant", False))
    lock_label = "COMPLIANT" if lock_ok else "CHECK REQUIRED"
    overlay_status, overlay_summary = _render_overlay_badge(overlay_receipt)

    lines = [
        "# JIF — Find the GIF You Mean",
        "",
        "## Blind A vs B vs C Evaluation",
        "",
        "| Variant | Precision@1 | NDCG@5 | MRR | Latency (ms) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for arm in ("A", "B", "C"):
        m = metrics[arm]
        lines.append(
            f"| {arm} | {m['precision_at_1']:.2f} | {m['ndcg_at_5']:.2f} | "
            f"{m['mrr']:.2f} | {m['latency_ms']:.1f} |"
        )

    lines.extend(
        [
            "",
            "## Personalization OFF vs ON",
            "",
            "| Mode | Precision@1 | NDCG@5 | MRR |",
            "| --- | ---: | ---: | ---: |",
            (
                f"| OFF | {pers['off']['precision_at_1']:.2f} | "
                f"{pers['off']['ndcg_at_5']:.2f} | {pers['off']['mrr']:.2f} |"
            ),
            (
                f"| ON | {pers['on']['precision_at_1']:.2f} | "
                f"{pers['on']['ndcg_at_5']:.2f} | {pers['on']['mrr']:.2f} |"
            ),
            "",
            "## Empirical gemini-helium-low Army Scorecard",
            "",
            f"- **Merged PRs:** {merged_prs}",
            f"- **First-Pass CI Rate:** {first_pass_rate * 100:.1f}%",
            f"- **PRs / hr:** {prs_per_hr:.2f}",
            f"- **Model-Lock Compliance:** {lock_label}",
            "",
            "## Ghost Hands Live Windows Overlay Verification",
            "",
            f"- **Status:** {overlay_status}",
            f"- **Summary:** {overlay_summary}",
            "",
        ]
    )

    samples = first_proof.get("provenance_samples") or first_proof.get("samples") or []
    if isinstance(samples, Sequence) and not isinstance(samples, (str, bytes)) and samples:
        lines.extend(["## Why this? — Modality-True Provenance", ""])
        for sample in samples:
            if not isinstance(sample, Mapping):
                continue
            query = _sanitize_text(sample.get("query", "Untitled query"))
            title = _sanitize_text(sample.get("title", "Selected clip"))
            beat_raw = sample.get("temporal_beat_verdict", sample.get("beat_verdict", "n/a"))
            beat = _sanitize_text(beat_raw)
            attr = _sanitize_text(sample.get("attribution", "Unknown source"))
            lines.append(f"- **{query}** -> {title} (temporal beat: `{beat}`; attribution: {attr})")
        lines.append("")

    return "\n".join(lines)


def _load_json(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build JIF HTML/Markdown showcase artifacts.")
    parser.add_argument("--first-proof", required=True, help="Path to first_proof JSON file.")
    parser.add_argument("--scorecard", required=True, help="Path to scorecard JSON file.")
    parser.add_argument(
        "--overlay-receipt",
        default=None,
        help="Optional Ghost Hands overlay receipt JSON.",
    )
    parser.add_argument(
        "--html-out",
        default=None,
        help="Output path for self-contained HTML showcase.",
    )
    parser.add_argument("--md-out", default=None, help="Output path for Markdown showcase.")
    args = parser.parse_args(argv)

    first_proof = _load_json(args.first_proof)
    scorecard = _load_json(args.scorecard)
    overlay_receipt = _load_json(args.overlay_receipt) if args.overlay_receipt else None

    if args.html_out:
        html_path = Path(args.html_out)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(
            build_showcase_html(first_proof, scorecard, overlay_receipt=overlay_receipt),
            encoding="utf-8",
        )
    if args.md_out:
        md_path = Path(args.md_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(
            build_showcase_markdown(first_proof, scorecard, overlay_receipt=overlay_receipt),
            encoding="utf-8",
        )
    if not args.html_out and not args.md_out:
        sys.stdout.write(
            build_showcase_markdown(first_proof, scorecard, overlay_receipt=overlay_receipt)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
