# JIF First Proof Benchmark Report

- **Mode:** `offline_synthetic`
- **Corpus Source:** `synthetic` (24 clips)
- **Queries Evaluated:** 24
- **Generated (UTC):** 2026-12-31T09:10:59.597166+00:00
- **Model Calls:** `jev_calls=0`, `video_judge_calls=0`

> **Blocker Note (Honesty Ladder):** Live `--wikimedia-live` execution was attempted first and failed with HTTP `429 Too many requests (f061ab2)` from `upload.wikimedia.org` while downloading `Animated_asd_laugh_icon_4.gif`. This report records the honest `--synthetic --offline` fallback run (`mode: offline_synthetic`, zero live model or judge calls fabricated).

## Arm Comparison (Precision@1, NDCG@5, MRR, Latency)

| Arm | Personalization | P@1 | NDCG@5 | MRR | p50 (ms) | p95 (ms) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| Arm A | off | 0.4167 | 0.3311 | 0.4167 | 0.51 | 0.83 |
| Arm B | off | 0.5000 | 0.3873 | 0.5139 | 3.40 | 9.73 |
| Arm C | off | 0.4167 | 0.3311 | 0.4167 | 4.69 | 7.95 |
| Arm A | on | 0.4167 | 0.3311 | 0.4167 | 0.54 | 1.53 |
| Arm B | on | 0.5000 | 0.3873 | 0.5139 | 2.43 | 7.07 |
| Arm C | on | 0.4167 | 0.3311 | 0.4167 | 4.35 | 6.09 |

## Blind Pairwise Win Rates

### Personalization: `off`

| Matchup | Left Win | Right Win | Tie | N |
| :--- | ---: | ---: | ---: | ---: |
| A vs B | 0.0000 | 0.1250 | 0.8750 | 24 |
| A vs C | 0.0000 | 0.0000 | 1.0000 | 24 |
| B vs C | 0.1250 | 0.0000 | 0.8750 | 24 |

### Personalization: `on`

| Matchup | Left Win | Right Win | Tie | N |
| :--- | ---: | ---: | ---: | ---: |
| A vs B | 0.0000 | 0.1250 | 0.8750 | 24 |
| A vs C | 0.0000 | 0.0000 | 1.0000 | 24 |
| B vs C | 0.1250 | 0.0000 | 0.8750 | 24 |
