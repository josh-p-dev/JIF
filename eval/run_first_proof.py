"""Blind A/B/C First Proof benchmark harness for JIF.

Compares three retrieval arms across Personalization OFF vs ON on the same
reaction clip corpus and ``eval/queries.json`` benchmark queries:

- **Arm A (Baseline Keyword BM25):** Raw query text directly to ``LocalReactionStore.search``.
- **Arm B (Multi-Angle Semantic Plan, Text-Only):** ``build_search_plan(turn)`` expanded
  multi-angle queries over ``LocalReactionStore`` (no contact-strip vision or video-judge).
- **Arm C (Full Modality-True Vision + Temporal):** Full ``JifPipeline`` with ``VisionRanker``
  (contact-strip ``still-gate`` + gated ``video-judge`` on ``temporal_arc=True`` queries).

Outputs reproducible JSON and optional publication-grade Markdown reports.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.corpus import (
    DEFAULT_QUERIES_PATH,
    fetch_wikimedia_reaction_corpus,
    generate_synthetic_reaction_corpus,
    load_benchmark_queries,
)
from jif.contracts import (
    ContextNeed,
    ContextSignal,
    ContextSlice,
    JifTurn,
)
from jif.packs import build_search_plan
from jif.pipeline import JifPipeline
from jif.stores import LocalReactionStore, ReactionClip
from jif.vision import VisionRanker

DEFAULT_JSON_OUT = Path("eval/results/first_proof_latest.json")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ARMS = ("A", "B", "C")


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1}


def _clip_tokens(clip: ReactionClip) -> set[str]:
    parts = [clip.title, clip.description, " ".join(clip.tags)]
    cue = clip.metadata.get("visual_cue")
    if isinstance(cue, str):
        parts.append(cue.replace("_", " "))
    motion = clip.metadata.get("motion_archetype")
    if isinstance(motion, str):
        parts.append(motion.replace("_", " "))
    return _tokenize(" ".join(parts))


def _relevance_grade(clip: ReactionClip, query_entry: dict[str, Any]) -> int:
    """Deterministic graded relevance in {0, 1, 2, 3} against query facets & tags."""
    tokens = _clip_tokens(clip)
    relevant_tags = _tokenize(" ".join(query_entry.get("relevant_tags") or ()))
    distractor_tags = _tokenize(" ".join(query_entry.get("distractor_tags") or ()))
    facets = query_entry.get("expected_facets") or {}
    cues = _tokenize(" ".join(facets.get("visual_cues") or ()))

    rel_hits = len(tokens & relevant_tags)
    cue_hits = len(tokens & cues)
    dist_hits = len(tokens & distractor_tags)

    raw = rel_hits + cue_hits - dist_hits
    if raw >= 2:
        return 3
    if raw == 1:
        return 2
    if rel_hits > 0 or cue_hits > 0:
        return 1
    return 0


def _precision_at_1(grades: Sequence[int]) -> float:
    if not grades:
        return 0.0
    return 1.0 if grades[0] >= 1 else 0.0


def _mrr(grades: Sequence[int]) -> float:
    for idx, grade in enumerate(grades, start=1):
        if grade >= 1:
            return 1.0 / idx
    return 0.0


def _ndcg_at_k(grades: Sequence[int], *, ideal_pool: Sequence[int], k: int = 5) -> float:
    if not grades or not ideal_pool:
        return 0.0

    def _dcg(seq: Sequence[int]) -> float:
        total = 0.0
        for idx, rel in enumerate(seq[:k], start=1):
            if rel > 0:
                total += ((2**rel) - 1) / math.log2(idx + 1)
        return total

    idcg = _dcg(sorted(ideal_pool, reverse=True))
    if idcg <= 0.0:
        return 0.0
    return min(1.0, max(0.0, _dcg(grades) / idcg))


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(float(ordered[idx]), 3)


def _make_persona_provider(persona_hint: str) -> Any:
    def _provider(need: ContextNeed) -> ContextSlice:
        signals: list[ContextSignal] = []
        if persona_hint.strip():
            signals.append(
                ContextSignal(
                    field="tone",
                    value=persona_hint.strip(),
                    basis="declared",
                    source_ref="eval/queries.json#persona_hint",
                    as_of="2026-12-31T00:00:00Z",
                )
            )
        return ContextSlice(
            slot=need.slot,
            status="ready" if signals else "empty",
            signals=signals,
            may_influence=["local_ranking"],
            processing="local_only",
            revision="1",
            stop_reason="sufficient" if signals else "exhausted",
        )

    return _provider


def _local_boost_clips(
    clips: list[ReactionClip],
    persona_hint: str,
) -> list[ReactionClip]:
    terms = _tokenize(persona_hint.replace("-", " "))
    if not terms:
        return clips

    def _score(clip: ReactionClip) -> int:
        return len(_clip_tokens(clip) & terms)

    return sorted(clips, key=_score, reverse=True)


def _manifest_to_clips(
    manifest: Sequence[dict[str, Any]],
    store_id: str = "local",
) -> list[ReactionClip]:
    clips: list[ReactionClip] = []
    for item in manifest:
        clip_id = str(item.get("clip_id") or "")
        path = str(item.get("path") or "")
        tags = tuple(str(t) for t in (item.get("tags") or ()))
        title = str(item.get("title") or clip_id)
        visual_cue = str(item.get("visual_cue") or "")
        motion = str(item.get("motion_archetype") or "")
        desc_parts = [p for p in (motion.replace("_", " "), visual_cue.replace("_", " ")) if p]
        description = " ".join(desc_parts)
        metadata = {
            "source": item.get("source", "synthetic"),
            "license": item.get("license", "CC0-1.0"),
            "attribution": item.get("attribution", ""),
            "visual_cue": visual_cue,
            "motion_archetype": motion,
            "can_ai_infer": True,
        }
        clips.append(
            ReactionClip(
                clip_id=clip_id,
                store_id=store_id,
                title=title,
                url_or_path=path,
                tags=tags,
                description=description,
                attribution=str(item.get("attribution") or "") or None,
                metadata=metadata,
            )
        )
    return clips


def _pairwise_blind_win_rates(
    per_query_arm_scores: dict[str, dict[str, float]],
    *,
    seed: int = 42,
) -> dict[str, dict[str, float]]:
    """Compute blind shuffled pairwise win rates across arms A, B, and C."""
    rng = random.Random(seed)
    pairs = (("A", "B"), ("A", "C"), ("B", "C"))
    tallies: dict[str, dict[str, float]] = {}

    for left, right in pairs:
        wins_left = 0.0
        wins_right = 0.0
        ties = 0.0
        total = 0

        for arm_scores in per_query_arm_scores.values():
            if left not in arm_scores or right not in arm_scores:
                continue
            # Shuffle presentation order so comparison is blind to arm identity.
            order = [left, right]
            rng.shuffle(order)
            score_map = {order[0]: arm_scores[order[0]], order[1]: arm_scores[order[1]]}
            s_left = score_map[left]
            s_right = score_map[right]
            if s_left > s_right + 1e-9:
                wins_left += 1.0
            elif s_right > s_left + 1e-9:
                wins_right += 1.0
            else:
                ties += 1.0
            total += 1

        denom = float(total) if total > 0 else 1.0
        key = f"{left}_vs_{right}"
        tallies[key] = {
            f"{left}_win_rate": round(wins_left / denom, 4),
            f"{right}_win_rate": round(wins_right / denom, 4),
            "tie_rate": round(ties / denom, 4),
            "comparisons": total,
        }
    return tallies


def run_benchmark(
    *,
    corpus_dir: Path | None = None,
    synthetic: bool = True,
    wikimedia_live: bool = False,
    offline: bool = True,
    limit_queries: int | None = None,
    queries_path: Path | None = None,
    max_results: int = 5,
) -> dict[str, Any]:
    """Execute the blind A/B/C First Proof benchmark and return the structured report dict."""
    if corpus_dir is None:
        base_dir = Path("eval/corpus_cache")
    else:
        base_dir = Path(corpus_dir)

    if wikimedia_live and not offline:
        manifest = fetch_wikimedia_reaction_corpus(base_dir, max_clips=24, offline=False)
        corpus_source = "wikimedia-commons"
    elif (base_dir / "manifest.json").is_file() and not synthetic:
        manifest = json.loads((base_dir / "manifest.json").read_text(encoding="utf-8"))
        corpus_source = "cached_manifest"
    else:
        manifest = generate_synthetic_reaction_corpus(base_dir, count=24)
        corpus_source = "synthetic"

    clips = _manifest_to_clips(manifest, store_id="local")
    store = LocalReactionStore(db_path=":memory:", store_id="local")
    store.index_clips(clips)

    queries = load_benchmark_queries(queries_path or DEFAULT_QUERIES_PATH)
    if limit_queries is not None:
        queries = queries[: max(1, int(limit_queries))]

    mode = "offline_synthetic" if offline else "live"
    privacy = "offline" if offline else "cloud_allowed"

    # Precompute ideal relevance pools across the full corpus for NDCG@5.
    ideal_pools: dict[str, list[int]] = {
        q["query_id"]: [_relevance_grade(clip, q) for clip in clips]
        for q in queries
    }

    summary_arms: dict[str, dict[str, Any]] = {}
    jev_calls = 0
    video_judge_calls = 0

    for personalization in ("off", "on"):
        per_query_arm_ndcg: dict[str, dict[str, float]] = {
            q["query_id"]: {} for q in queries
        }

        for arm in _ARMS:
            p1_list: list[float] = []
            ndcg5_list: list[float] = []
            mrr_list: list[float] = []
            latencies_ms: list[float] = []

            for q_entry in queries:
                qid = q_entry["query_id"]
                query_text = q_entry["query"]
                persona_hint = q_entry.get("persona_hint", "")
                turn_personalization = "optional" if personalization == "on" else "off"
                turn = JifTurn(
                    session_id=f"bench-{qid}-{arm}-{personalization}",
                    base_revision=0,
                    text=query_text,
                    privacy=privacy,
                    personalization=turn_personalization,
                    max_results=max_results,
                )

                t0 = time.perf_counter()
                if arm == "A":
                    results = store.search(query_text, limit=max_results, offline=offline)
                    if personalization == "on":
                        results = _local_boost_clips(results, persona_hint)
                elif arm == "B":
                    plan = build_search_plan(turn)
                    seen: set[str] = set()
                    results = []
                    for angle_q in plan.queries:
                        for clip in store.search(angle_q.text, limit=max_results, offline=offline):
                            if clip.clip_id not in seen:
                                seen.add(clip.clip_id)
                                results.append(clip)
                    if personalization == "on":
                        results = _local_boost_clips(results, persona_hint)
                    results = results[:max_results]
                else:
                    provider = (
                        _make_persona_provider(persona_hint)
                        if personalization == "on"
                        else None
                    )
                    ranker = VisionRanker(
                        top_k_temporal=3 if q_entry.get("temporal_arc") else 0,
                    )
                    pipeline = JifPipeline(
                        stores=[store],
                        context_provider=provider,
                        vision_ranker=ranker,
                        enable_vision=True,
                    )
                    pipe_res = pipeline.run(turn)
                    results = pipe_res.results
                    if not offline:
                        jev_calls += len(pipe_res.ranked)
                        if q_entry.get("temporal_arc"):
                            video_judge_calls += sum(
                                1
                                for item in pipe_res.ranked
                                if item.provenance.temporal_score is not None
                            )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(elapsed_ms)

                grades = [_relevance_grade(clip, q_entry) for clip in results]
                p1 = _precision_at_1(grades)
                ndcg5 = _ndcg_at_k(grades, ideal_pool=ideal_pools[qid], k=5)
                mrr_val = _mrr(grades)

                p1_list.append(p1)
                ndcg5_list.append(ndcg5)
                mrr_list.append(mrr_val)
                per_query_arm_ndcg[qid][arm] = ndcg5

            n = float(len(queries)) if queries else 1.0
            key = f"arm_{arm}_personalization_{personalization}"
            summary_arms[key] = {
                "arm": arm,
                "personalization": personalization,
                "precision_at_1": round(sum(p1_list) / n, 4),
                "ndcg_at_5": round(sum(ndcg5_list) / n, 4),
                "mrr": round(sum(mrr_list) / n, 4),
                "p50_latency_ms": _percentile(latencies_ms, 50.0),
                "p95_latency_ms": _percentile(latencies_ms, 95.0),
            }

        summary_arms[f"blind_pairwise_personalization_{personalization}"] = (
            _pairwise_blind_win_rates(per_query_arm_ndcg)
        )

    store.close()

    return {
        "schema_version": "1.0",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "corpus_source": corpus_source,
        "corpus_size": len(clips),
        "query_count": len(queries),
        "model_calls": {
            "jev_calls": jev_calls,
            "video_judge_calls": video_judge_calls,
        },
        "arms": summary_arms,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a publication-grade Markdown summary of the First Proof benchmark."""
    lines = [
        "# JIF First Proof Benchmark Report",
        "",
        f"- **Mode:** `{report['mode']}`",
        f"- **Corpus Source:** `{report['corpus_source']}` ({report['corpus_size']} clips)",
        f"- **Queries Evaluated:** {report['query_count']}",
        f"- **Generated (UTC):** {report['generated_utc']}",
        f"- **Model Calls:** `jev_calls={report['model_calls']['jev_calls']}`, "
        f"`video_judge_calls={report['model_calls']['video_judge_calls']}`",
        "",
        "## Arm Comparison (Precision@1, NDCG@5, MRR, Latency)",
        "",
        "| Arm | Personalization | P@1 | NDCG@5 | MRR | p50 (ms) | p95 (ms) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    arms = report.get("arms") or {}
    for personalization in ("off", "on"):
        for arm in _ARMS:
            row = arms.get(f"arm_{arm}_personalization_{personalization}")
            if not row:
                continue
            lines.append(
                f"| Arm {arm} | {personalization} | "
                f"{row['precision_at_1']:.4f} | {row['ndcg_at_5']:.4f} | "
                f"{row['mrr']:.4f} | {row['p50_latency_ms']:.2f} | "
                f"{row['p95_latency_ms']:.2f} |"
            )

    lines.extend(["", "## Blind Pairwise Win Rates", ""])
    for personalization in ("off", "on"):
        pairwise = arms.get(f"blind_pairwise_personalization_{personalization}") or {}
        lines.append(f"### Personalization: `{personalization}`")
        lines.append("")
        lines.append("| Matchup | Left Win | Right Win | Tie | N |")
        lines.append("| :--- | ---: | ---: | ---: | ---: |")
        for key, vals in pairwise.items():
            left, right = key.split("_vs_")
            lines.append(
                f"| {left} vs {right} | "
                f"{vals[f'{left}_win_rate']:.4f} | "
                f"{vals[f'{right}_win_rate']:.4f} | "
                f"{vals['tie_rate']:.4f} | {vals['comparisons']} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the blind A/B/C First Proof benchmark harness for JIF."
    )
    parser.add_argument("--corpus-dir", type=Path, default=None, help="Directory for corpus files.")
    parser.add_argument(
        "--wikimedia-live",
        action="store_true",
        help="Fetch live CC0/PD clips from Wikimedia Commons (requires network).",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        default=False,
        help="Use deterministic synthetic animated GIF corpus.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        default=False,
        help="Run strictly offline with zero network calls.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        default=False,
        help="Force live hosted Jev + video-judge calls (offline=False) even with --synthetic.",
    )
    parser.add_argument(
        "--limit-queries",
        type=int,
        default=None,
        help="Evaluate only the first N benchmark queries.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=DEFAULT_JSON_OUT,
        help="Output path for reproducible JSON results.",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=None,
        help="Optional output path for Markdown report.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for the First Proof benchmark harness."""
    args = _build_parser().parse_args(argv)
    use_synthetic = args.synthetic or not args.wikimedia_live
    use_offline = False if args.live else (args.offline or not args.wikimedia_live)

    report = run_benchmark(
        corpus_dir=args.corpus_dir,
        synthetic=use_synthetic,
        wikimedia_live=args.wikimedia_live,
        offline=use_offline,
        limit_queries=args.limit_queries,
    )

    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.md_out is not None:
        md_out = Path(args.md_out)
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown_report(report), encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
