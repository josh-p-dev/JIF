# JIF Architecture

JIF is structured as a clean, modular Python package under `src/jif/` backed by `smartscript-depot>=0.4.1`, Pillow, HTTPX, and SQLite FTS5. It enforces strict separation between blended semantic ranking and native third-party tabs (GIPHY ToS compliance), as well as local-first privacy isolation.

## System Dataflow

```mermaid
flowchart TD
    User["User (CLI / Overlay / Tray)"] --> CLI["src/jif/cli.py & ui/overlay_win.py"]
    CLI --> Pipeline["src/jif/pipeline.py (JifPipeline)"]
    Pipeline --> Contracts["src/jif/contracts.py (Turn & Clip Contracts)"]
    Pipeline --> ContextGuard["Privacy & Context Isolation"]

    ContextGuard -->|"Blended Recall (local_only safe)"| Local["stores/local_folder.py (SQLite FTS5)"]
    ContextGuard -->|"Outbound Safe Query"| Wiki["stores/wikimedia.py"]
    ContextGuard -->|"Outbound Safe Query"| Klipy["stores/klipy_tenor.py"]
    ContextGuard -->|"Unreordered Native Query"| Giphy["stores/giphy_native.py"]

    Local --> Ranker["vision/ranker.py"]
    Wiki --> Ranker
    Klipy --> Ranker

    Ranker --> StillGate["vision/still_gate.py & contact_strip.py"]
    StillGate --> VideoJudge["vision/video_judge.py & vibe_match.py"]
    VideoJudge --> Taste["taste.py (Optional Local Audience Profile)"]
    Taste --> BlendedOut["Blended Ranked Results + 'Why this?'"]

    Giphy -->|"Bypass AI Vision & Reranking"| NativeTab["Dedicated GIPHY (Native) Tab"]

    BlendedOut --> UI["Overlay Grid / Clipboard / CLI JSON"]
    NativeTab --> UI
```

## `src/jif/` Module Map

### Core Orchestration & Domain
| Module | Responsibility |
| :--- | :--- |
| `src/jif/__init__.py` | Package entrypoint and version metadata. |
| `src/jif/cli.py` | Flagship CLI (`search`, `overlay`, `index`, `save`, `tray`, `profile`, `bench`, `doctor`). |
| `src/jif/contracts.py` | Shared schemas, turn/clip contracts, and validation helpers. |
| `src/jif/pipeline.py` | End-to-end `JifPipeline` supporting synchronous and progressive recall-then-rank execution. |
| `src/jif/session.py` | Interactive query session state and refinement handling. |
| `src/jif/stash.py` | Personal reaction stash for saving local files and URLs. |
| `src/jif/taste.py` | Local audience taste profiles (`work_slack`, `friends_discord`, `public_x`). |
| `src/jif/packs.py` | Reaction pack definitions and loading. |
| `src/jif/packs_exchange.py` | Import/export exchange format for reaction packs. |
| `src/jif/forge.py` | Pack/asset creation and transformation utilities. |
| `src/jif/sculptor.py` | Query and candidate shaping helpers. |
| `src/jif/reply_radar.py` | Context-aware reaction suggestion helpers. |

### Stores (`src/jif/stores/`)
| Module | Responsibility |
| :--- | :--- |
| `src/jif/stores/base.py` | Store interface, permission flags, and metadata contracts. |
| `src/jif/stores/local_folder.py` | Local `.gif`/`.webp` folder indexer and SQLite FTS5 search store. |
| `src/jif/stores/wikimedia.py` | Wikimedia Commons reaction media store. |
| `src/jif/stores/klipy_tenor.py` | Klipy/Tenor outbound reaction store adapter. |
| `src/jif/stores/giphy_native.py` | Strict native GIPHY adapter (never reordered, never blended, never sent to AI vision). |

### Vision & Ranking (`src/jif/vision/`)
| Module | Responsibility |
| :--- | :--- |
| `src/jif/vision/preindex.py` | Offline/local visual pre-indexing pipeline (`VisualPreIndexer`). |
| `src/jif/vision/contact_strip.py` | Multi-frame contact-strip generator for GIF/WebP clips. |
| `src/jif/vision/still_gate.py` | Fast still-frame visual gating (Arm B stage). |
| `src/jif/vision/vibe_match.py` | Semantic vibe alignment scoring. |
| `src/jif/vision/video_judge.py` | Multi-frame video-judge evaluation (Arm C stage). |
| `src/jif/vision/ranker.py` | Blended candidate ranking and `"Why this?"` explanation builder. |

### UI & OS Integration (`src/jif/ui/`)
| Module | Responsibility |
| :--- | :--- |
| `src/jif/ui/overlay_win.py` | DPI-aware dark-mode Windows overlay palette (`JIF — Find the GIF You Mean`). |
| `src/jif/ui/gif_player.py` | Looping animated GIF/WebP renderer for the overlay grid. |
| `src/jif/ui/hotkey_win.py` | Win32 global hotkey manager (`Ctrl+Alt+G`). |
| `src/jif/ui/tray_win.py` | Windows system tray daemon. |
| `src/jif/ui/clipboard_win.py` | Windows clipboard copy helper for selected reactions. |
| `src/jif/ui/state.py` | UI state model for tabs, Pin/Exclude chips, and search refinement. |
| `src/jif/ui/web_studio.py` | Browser-based studio interface. |

## Core Contracts & Invariants

### 1. Strict GIPHY ToS Isolation
Enforced by `tests/test_store_permissions.py`:
- GIPHY results are **never reordered** by JIF ranking algorithms.
- GIPHY results are **never mixed** into blended search grids alongside local or other store results.
- GIPHY frames are **never submitted** to AI vision models (`still_gate`, `video_judge`, or `preindex`).
- GIPHY responses are routed exclusively to the dedicated **GIPHY (Native)** tab.

### 2. Privacy & Context Isolation
Enforced by `tests/test_context_isolation.py`:
- `local_only` and `local_ranking` signals remain strictly local and **never leak** into outbound HTTP queries.
- Running with `--offline` disables all external store calls and network fetches.
- Audience taste profiles stay in a local SQLite database and can be inspected or reset at any time via `jif profile`.

### 3. Honesty Ladder
Every benchmark and verification report distinguishes clearly between:
- **Intended:** Planned capabilities or follow-up improvements.
- **Implemented:** Code present in `src/jif/` with tests.
- **Unit-Verified:** Automated checks (`pytest`, `ruff`) passing locally.
- **Live-Verified:** End-to-end execution with recorded receipts (e.g., [FIRST_PROOF_REPORT.md](FIRST_PROOF_REPORT.md) and [OVERLAY_VERIFICATION.md](OVERLAY_VERIFICATION.md)), including honest disclosure of limitations such as `dismissed_via_escape=false` and near-coin-flip `480x372` visual audit probabilities (`0.49/0.51`, `0.48/0.52`, `0.44/0.56`).

### 4. Runtime Isolation & Licensing
- Zero external orchestration dependencies in `src/jif/` or `pyproject.toml` (enforced by `tests/test_no_fractalpus_dep.py`).
- Licensed under `MITNC-1.0`.
