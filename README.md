# JIF — Find the GIF You Mean

JIF is a modality-true semantic reaction GIF finder built on [`smartscript-depot`](pyproject.toml). It combines fast lexical recall with visual reaction ranking, local-first privacy isolation, strict GIPHY Terms of Service separation, and a dark-mode Windows overlay palette.

- **License:** `MITNC-1.0`
- **Python:** `>=3.11`
- **Runtime Core:** `smartscript-depot>=0.4.1`, `pillow>=10.0.0`, `httpx>=0.27.0`, `jsonschema>=4.21.0`

## Highlights

- **Modality-True Ranking:** Progressive pipeline moving from fast local/store recall (Arm A) through still/contact-strip visual reranking (Arm B) to full video-judge evaluation (Arm C).
- **Privacy & Context Isolation:** `local_only` and `local_ranking` signals never leak into outbound store queries. Offline mode disables all network stores cleanly.
- **Strict GIPHY ToS Separation:** GIPHY results are never reordered, never mixed into blended grids, and never submitted to AI vision models. They appear exclusively in a dedicated native tab.
- **Joyful CLI & Windows Overlay:** Search, index local folders, save reactions to a personal stash, inspect audience taste profiles (`work_slack`, `friends_discord`, `public_x`), run benchmarks, and launch the DPI-aware overlay (`Ctrl+Alt+G`).

## Quickstart

Install in editable mode with development tools:

```bash
python -m pip install -e ".[dev]"
```

Run a health check:

```bash
jif doctor
```

Search local clips offline with `"Why this?"` scoring breakdowns:

```bash
jif search "awkward blinking reaction" --offline --local-dir ./my_gifs --why
```

Launch the dark-mode Windows overlay in demo mode (no global hotkey registration):

```bash
python -m jif.ui.overlay_win --demo --no-hotkey
```

## CLI Commands

| Command | Purpose |
| :--- | :--- |
| `jif search <query>` | Search reaction GIFs (`--offline`, `--json`, `--why`, `--local-dir`, `--wikimedia`, `--audience`, `--limit`, `--progressive`). |
| `jif overlay` | Launch the dark-mode overlay palette (`--demo`, `--fixture-dir`, `--hotkey`, `--no-hotkey`, `--local-dir`). |
| `jif index <folder>` | Index a local folder of `.gif`/`.webp` files into SQLite FTS5 (`--db`, `--recursive`, `--prune`, `--vision`, `--offline`). |
| `jif save <path_or_url>` | Save a reaction GIF into your personal stash (`--stash-dir`, `--title`, `--tags`, `--note`, `--offline`). |
| `jif tray` | Launch the Windows system tray daemon (`--hotkey`, `--audience`, `--demo`). |
| `jif profile <list\|show\|reset>` | Inspect or reset local audience taste profiles (`work_slack`, `friends_discord`, `public_x`). |
| `jif bench` | Run the first-proof benchmark harness (`--offline`, `--output-dir`, `--limit`). |
| `jif doctor` | Check Python, Pillow, SQLite FTS5, `smartscript-depot`, env key presence, and Win32 hotkey availability (`--json`). |

## Live Benchmark Results (`first_proof_latest.json`)

From the latest live run on a synthetic 24-clip corpus across 6 queries (`jev_calls=60`, `video_judge_calls=36`), with **personalization off**:

| Arm | P@1 | NDCG@5 | MRR | p50 (ms) | p95 (ms) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Arm A** (baseline recall) | 0.5000 | 0.4565 | 0.5000 | 0.264 | 0.792 |
| **Arm B** (still/strip visual rerank) | 0.6667 | 0.6027 | 0.6667 | 4.158 | 5.249 |
| **Arm C** (video-judge rerank) | 0.6667 | 0.6027 | 0.6667 | 1865.169 | 1967.889 |

- **Headline Lift (Arm A -> Arm B/C, personalization off):**
  - **Precision@1:** `+33.3%` (`0.5000` -> `0.6667`)
  - **NDCG@5:** `+32.0%` (`0.4565` -> `0.6027`)

See [docs/FIRST_PROOF_REPORT.md](docs/FIRST_PROOF_REPORT.md) and [eval/results/first_proof_latest.json](eval/results/first_proof_latest.json) for full results including personalization-on metrics and blind pairwise win rates.

## Live Overlay Verification Summary

Verified live using `python -m jif.ui.overlay_win --demo --no-hotkey` at `1095x849 px` (DPI-aware):

- **Looping animation:** `animation_verified_live=true` (pixel delta `0.01856`)
- **Typing refinement:** pixel delta `0.01983`
- **Pin/Exclude chips:** pixel delta `0.45145`
- **GIPHY (Native) tab click:** pixel delta `0.00355`
- **Honest limitations:** `dismissed_via_escape=false` in this run, and the downscaled `480x372 px` hosted `jev-1.16.0` visual audit returned near-coin-flip probabilities (`0.49/0.51`, `0.48/0.52`, `0.44/0.56`). A higher-resolution follow-up audit and dedicated Escape-dismissal check are planned.
- **Privacy:** Zero screenshots were committed to git.

See [docs/OVERLAY_VERIFICATION.md](docs/OVERLAY_VERIFICATION.md) for the complete verification receipt.

## Architecture & Verification

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Dataflow diagram, `src/jif/` module map, Honesty Ladder, and GIPHY ToS / privacy isolation contracts.
- Run tests and lint:

```bash
ruff check src tests
pytest -q
```

## License

Released under **MITNC-1.0**.
