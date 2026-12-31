# JIF First Proof Benchmark Report

- **Mode:** `live`
- **Corpus Source:** `synthetic` (24 clips)
- **Queries Evaluated:** 6
- **Generated (UTC):** 2026-12-31T09:30:25.875808+00:00
- **Model Calls:** `jev_calls=60`, `video_judge_calls=36`

## Arm Comparison (Precision@1, NDCG@5, MRR, Latency)

| Arm | Personalization | P@1 | NDCG@5 | MRR | p50 (ms) | p95 (ms) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| Arm A | off | 0.5000 | 0.4565 | 0.5000 | 0.26 | 0.79 |
| Arm B | off | 0.6667 | 0.6027 | 0.6667 | 4.16 | 5.25 |
| Arm C | off | 0.6667 | 0.6027 | 0.6667 | 1865.17 | 1967.89 |
| Arm A | on | 0.5000 | 0.4565 | 0.5000 | 0.25 | 0.65 |
| Arm B | on | 0.6667 | 0.6027 | 0.6667 | 2.27 | 3.21 |
| Arm C | on | 0.6667 | 0.5970 | 0.6667 | 1806.21 | 1935.23 |

## Blind Pairwise Win Rates

### Personalization: `off`

| Matchup | Left Win | Right Win | Tie | N |
| :--- | ---: | ---: | ---: | ---: |
| A vs B | 0.0000 | 0.1667 | 0.8333 | 6 |
| A vs C | 0.0000 | 0.1667 | 0.8333 | 6 |
| B vs C | 0.0000 | 0.0000 | 1.0000 | 6 |

### Personalization: `on`

| Matchup | Left Win | Right Win | Tie | N |
| :--- | ---: | ---: | ---: | ---: |
| A vs B | 0.0000 | 0.1667 | 0.8333 | 6 |
| A vs C | 0.1667 | 0.1667 | 0.6667 | 6 |
| B vs C | 0.1667 | 0.0000 | 0.8333 | 6 |
