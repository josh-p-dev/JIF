# JIF — Project Cartridge (`AGENTS.md`)

<!-- FRACTALPUS:MANAGED:START -->
> **Layer 1 Org OS:** Powered by **Fractalpus** (`fractalpus.config.json` + `.ops/fractalpus.json`).
> **Live State:** Read `.ops/CURRENT.md` and `.ops/MISSION.json` at session start before editing or dispatching work.

### Model Tiers & Org Routing
Model tiers and banned models are configured in **one place**: `.ops/fractalpus.json` (overriding the plugin default `fractalpus.config.json`).
Update tiers in one command:
```bash
fractalpus models set --l0 <model> --l1 <model> --l2 <model> --worker <model>
```
- **L0 (`gemini-4-neon-xhigh`):** Portfolio strategy, ground-truth checks, and cross-shift coordination.
- **L1 (`gemini-helium-high`):** Domain lead owning a coherent workstream and dispatching L2 -> Mode A L3 -> worker lanes.
- **L2 (`gemini-helium-medium`):** Feature coordinator driving scoped branches via Mode A L3 -> atomic workers.
- **Workers (`gemini-helium-low`):** Disjoint leaf authors, investigators, and verifiers (under L3).
- **Banned (universal):** `flash_lite, flash-lite, claude, anthropic, opus, sonnet, haiku, hydrogen`
- **Topology Caps (`#unlimited` default):** `topology.max_parallel_l1=unlimited` (`null`), `topology.max_parallel_l2_per_l1=unlimited` (`null`), `topology.max_parallel_l3_per_l2=unlimited` (`null`), `topology.max_subagents_per_l3=unlimited` (`null`), `topology.max_workers_per_l2=unlimited` (`null`), `planning.default_max_l2_per_l1=unlimited` (`null`). Unbounded `#unlimited` effective parallelism—bounded *only* by strict disjoint file ownership and real task coupling—is Fractalpus's core superpower; arbitrary slot caps are anti-patterns that throttle throughput for no safety gain. (Users may still opt into custom numeric caps during onboarding for strict API/hardware budgets, though `unlimited` is extremely highly recommended.)
- **Adaptive Topology:** Strict 4-tier (`L0 -> L1 -> L2 -> Mode A L3 -> atomic /swarm workers & subagents`) for multi-subsystem waves; 1-hop sniper fast path (`fractalpus bus launch-sniper`) for focused fixes.
- **Living Organism CLI:** `fractalpus status` · `fractalpus doctor` · `fractalpus capabilities --verify-live` · `fractalpus rsi`

### Core Engineering Laws
- **Honesty Ladder:** Never conflate *Intended*, *Implemented*, *Tested*, *Merged*, and *Verified Live*. Attach command receipts to every claim.
- **Small Real PRs:** Land changes on feature branches -> open PR -> independent review -> merge -> fast-forward `main`. Never force-push or bypass hooks.
- **Disjoint Ownership:** One writer per file. Parallel workers share a workspace only on strictly disjoint file sets.
- **Zero Secrets:** Never commit API keys, tokens, private credentials, or machine-local usernames/paths.
- **Ghost Hands (Default-ON, `ghost_hands.enabled: true`):** Tier A runs autonomous hyper-parallel real-browser and native desktop automation in isolated virtual desktops/tab groups; Tier B auto-pauses per-tab/action for explicit human confirmation on payments, external posts/messages, destructive mutations, or login/MFA/CAPTCHA walls.
- **Hard Privacy Rail:** Real desktop/browser captures stay strictly private/local outside git (`.ops/`, `.ops/captures/`, `*.ghost-hands-capture.png`, `*.ghost-hands-capture.mp4` excluded via `.gitignore`); never commit real PC screenshots/video or post them externally.
- **Hosted-Jev Honesty:** Jev Vision and System-1 triage invoke the hosted `jev-1.16.0` API with verifiable receipts (never claim local-only or zero-cost Jev execution).

### 4-System Yin-Yang Keys & Full Power Playbook
- **[HIGHLY RECOMMENDED] Keys (echo-free):** `fractalpus keys set --both --prompt --whitelist-recommended --verify-live` (OpenRouter `deepseek/deepseek-v4.1-flash-1214` + Jev `jev-1.16.0`; hooks/SmartScripts/Auto-Composer/HyperSquadRunner, offline fail-open).
- **4-System Stack:** `Blood S0` (`<5ms` `fractalpus-native`) + `Jev S1` (`act/escalate/hold`, `fractalpus jev-craft`) + `Embedded DeepSeek S2` (`intel`, `embedded_s2`, `compose`, `HyperSquadRunner`) + `Frontier L0-L4` (`bus launch --manifest`, `launch-sniper`).
- **Ghost Hands (`v4`):** `fractalpus hands`.
- **23-Tool MCP & `C5` Tablets:** `octopus_brain`, `wave_compile`, `octopus_quality`, `epistemic_tablets`, `astra_sniper`.
- **Quality/Races/Media:** `verify-falsify`, `bon-mav race`, `humanizer`, `podcast`.
<!-- FRACTALPUS:MANAGED:END -->

## 3. Project-Specific Rules
- **Detected Stack:** Python (pytest, ruff)
- **Build:** `python -m pip install -e .`
- **Test:** `pytest -q`
- **Lint:** `ruff check src tests eval`
- **Pre-PR Verify:** `ruff check src tests` -> `pytest -q`
- Align local checks with configured CI (`.github/workflows/ci.yml`) before requesting review.

### Non-Negotiable JIF Invariants
- **License (`MITNC-1.0`):** Zero Claude/Anthropic references, dependencies, models, or code anywhere.
- **Runtime Isolation:** Zero `fractalpus` runtime imports in `src/jif/` or `pyproject.toml` (`tests/test_no_fractalpus_dep.py` MUST stay green forever). Fractalpus is the build/ops org OS; `smartscript-depot>=0.4.1` is JIF's runtime engine.
- **Strict GIPHY ToS Isolation:** `tests/test_store_permissions.py` and `tests/test_context_isolation.py` MUST stay green forever — never reorder GIPHY results, never mix GIPHY into blended grids, never submit GIPHY frames to AI vision, and never leak `local_only` / `local_ranking` context signals to outbound queries.
- **Controlled Model Experiment Lock (Repo-Local `.ops/fractalpus.json`):** `L0 = gemini-4-neon-high`; EVERY tier below L0 (`l1`, `l2`, `l3`, `l3_subagent`, `worker`, `subagent`, `peer_sniper`, `native_verifier`) = `gemini-helium-low`; `auto_transmission = false`, `min_gear = eco`, `max_gear = eco`, `supervisor.auto_escalate_model = false`, `#unlimited` disjoint parallelism (`null` caps). Do NOT touch global config or upshift child tiers.
