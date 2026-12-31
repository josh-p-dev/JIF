# JIF — Find the GIF You Mean

> Initial showcase structure (Epic #45 / Issue #48). Numbers will be refreshed
> from live Wave 3 proof, scorecard, and overlay verification receipts using
> `scripts/build_showcase.py`.

## Blind A vs B vs C Evaluation

| Variant | Precision@1 | NDCG@5 | MRR | Latency (ms) |
| --- | ---: | ---: | ---: | ---: |
| A | _pending_ | _pending_ | _pending_ | _pending_ |
| B | _pending_ | _pending_ | _pending_ | _pending_ |
| C | _pending_ | _pending_ | _pending_ | _pending_ |

## Personalization OFF vs ON

| Mode | Precision@1 | NDCG@5 | MRR |
| --- | ---: | ---: | ---: |
| OFF | _pending_ | _pending_ | _pending_ |
| ON | _pending_ | _pending_ | _pending_ |

## Why this? — Modality-True Provenance

Sample provenance cards (rubric scores, temporal beat verdicts, and attribution)
will be populated by `scripts/build_showcase.py`.

## Empirical gemini-helium-low Army Scorecard

- **Merged PRs:** _pending_
- **First-Pass CI Rate:** _pending_
- **PRs / hr:** _pending_
- **Model-Lock Compliance:** _pending_

## Ghost Hands Live Windows Overlay Verification

- **Status:** PENDING
- **Summary:** Live Windows overlay verification receipt pending (strictly sanitized, zero private screenshot paths).

## Regenerate

```bash
python scripts/build_showcase.py \
  --first-proof <first_proof.json> \
  --scorecard <scorecard.json> \
  --overlay-receipt <overlay_receipt.json> \
  --html-out showcase.html \
  --md-out docs/SHOWCASE.md
```
