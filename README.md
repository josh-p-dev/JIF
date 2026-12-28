# JIF — Find the GIF You Mean

**JIF** is a standalone, modality-true semantic reaction GIF finder powered by [Smartscript-Depot](https://github.com/josh-p-dev/Smartscript-Depot) (`MITNC-1.0`, zero Fractalpus runtime dependency).

> *I know the reaction I want to send. I have no idea what tags somebody gave it.*

## Architecture

- **Contracts (`schemas/jif-contracts.schema.json`, `src/jif/contracts.py`):** Strict JSON Schema Draft 2020-12 validation for `jif.turn.v1`, `jif.plan.v1`, `context.need.v1`, and `context.slice.v1`.
- **Session (`src/jif/session.py`):** Revision history, clip/facet pinning, undo/branch, and `barge-in-turn` integration.
- **Permissioned Stores (`src/jif/stores/`):**
  - `LocalReactionStore` — offline-capable local reaction library with SQLite FTS5 index.
  - `WikimediaCommonsStore` — Wikimedia Commons CirrusSearch (`filemime:"image/gif"`) with license & attribution preservation.
  - `GiphyNativeStore` — opt-in, strictly isolated provider-native tab enforcing GIPHY ToS (no reordering, no grid mixing, no AI frame submission).
- **Modality-True Vision (`src/jif/vision/`):**
  - Local animated GIF/WebP contact-strip sampler (`280–1568px` with elapsed-ms annotations).
  - `still-gate` via `depot://multimodal/still-gate` (`jev-1.16.0` `POST /v1/systemone`), with explicit `metadata_only` fallback when offline/unconfigured.
  - `video-judge` via `depot://multimodal/video-judge` for temporal nuances (pause-before-nod, loop-seam ambiguity).
- **Pipeline (`src/jif/pipeline.py`):** Composes `do(...)` across `barge-in-turn`, `depot://context/descend` (`local_only` / `local_ranking`), `jif/plan`, permissioned stores, modality-true vision, and `jif/select`.
- **Native Windows Overlay (`src/jif/ui/overlay_win.py`):** Lightweight global-hotkey (`Ctrl+Alt+G`) palette with looping GIF tiles, pin chips, isolated native tab, and `"Why this?"` provenance.
- **First Proof Benchmark (`eval/run_first_proof.py`):** Blind A/B/C evaluation harness comparing keyword search, expanded multi-angle queries, and full modality-true visual/temporal ranking across Personalization OFF/ON.

## License

Licensed under **MIT + NO CLAUDE License (`MITNC-1.0`)**. See [LICENSE](LICENSE).
