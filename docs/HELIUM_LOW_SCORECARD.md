# JIF Helium-Low Controlled Experiment Scorecard

## Summary

| Metric | Value |
| --- | --- |
| Total PRs (>= #2) | 35 |
| Merged / Open / Closed (unmerged) | 34 / 0 / 1 |
| First-Pass CI Green | 32 / 35 (91.4%) |
| Total Commits (avg / PR) | 41 (1.17) |
| Diff Volume (+ / - / files) | +17654 / -131 / 85 |
| Median Cycle Time (min) | 1.42 |
| Throughput (PRs / hour) | 30.64 |
| Model-Lock Audit | **PASS** (0 violations) |

## Model-Lock Audit

| Field | Value |
| --- | --- |
| Config Path | `d:\OBSIDIAN_VAULT_MAIN\Projects\JIF\.ops\fractalpus.json` |
| `models.l0` | `gemini-4-neon-high` |
| `models.l1` | `gemini-helium-low` |
| `models.l2` | `gemini-helium-low` |
| `models.l3` | `gemini-helium-low` |
| `models.l3_subagent` | `gemini-helium-low` |
| `models.worker` | `gemini-helium-low` |
| `models.subagent` | `gemini-helium-low` |
| `models.peer_sniper` | `gemini-helium-low` |
| `gear_state.auto_transmission` | `False` |
| `gear_state.min_gear` / `max_gear` | `eco` / `eco` |
| `supervisor.auto_escalate_model` | `False` |
| Shift Cards Checked (child) | 248 (98) |

## Failure Taxonomy (Retries & Failed Checks)

| Category | Count |
| --- | --- |
| lint | 0 |
| test | 0 |
| ci | 0 |
| merge_conflict | 2 |
| other | 4 |

## Per-PR Ledger

| PR | State | Branch | Commits | + / - | Files | Cycle (min) | First-Pass Green | Title |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| #26 | MERGED | `sniper/e1-1-d06244` | 1 | +59/-2 | 4 | 1.40 | yes | [Sniper E1.1] Foundation |
| #27 | MERGED | `sniper/e1-3-3705e2` | 1 | +328/-0 | 2 | 1.63 | yes | [E1.3] Upgrade LocalReactionStore with incremental folder ingest |
| #28 | MERGED | `sniper/e1-2` | 1 | +477/-0 | 2 | 1.32 | yes | [E1.2] Finish WikimediaCommonsStore |
| #29 | MERGED | `feat/e1-4-packs` | 1 | +600/-0 | 5 | 1.53 | yes | feat(packs): JIF smartscript.v2.1 packs (E1.4) |
| #30 | MERGED | `sniper/e2-3` | 1 | +388/-0 | 2 | 1.25 | yes | feat(vision): add VideoJudgeEvaluator (E2.3) |
| #31 | MERGED | `feat/e2-2-still-gate` | 1 | +421/-0 | 2 | 1.15 | yes | feat(vision): StillGateEvaluator with fail-closed GIPHY fence |
| #32 | MERGED | `feat/e2-1-contact-strip` | 1 | +354/-0 | 2 | 0.82 | yes | feat(vision): add contact-strip sampler (E2.1) |
| #33 | MERGED | `feat/e3-1-win-primitives` | 1 | +596/-0 | 3 | 1.55 | yes | feat(ui): Windows hotkey and clipboard primitives (#14) |
| #34 | CLOSED | `feat/e3-2-gif-player-state` | 1 | +596/-0 | 3 | - | yes | feat(ui): looping GIF player & overlay state controller (E3.2) |
| #35 | MERGED | `feat/e4-1-eval-corpus` | 1 | +781/-0 | 3 | 2.28 | yes | feat(eval): add reaction corpus and 24 non-literal queries (E4.1) |
| #36 | MERGED | `feat/e5-1-telemetry-auditor` | 1 | +804/-0 | 2 | 1.95 | yes | feat(telemetry): pure-stdlib Helium-Low telemetry collector and model-lock auditor (#24) |
| #37 | MERGED | `feat/e2-4-vision-ranker` | 2 | +1452/-0 | 5 | 2.00 | no | feat(vision): add VisionRanker and jif.vision public exports (#12) |
| #38 | MERGED | `feat/e3-2-gif-player-state-clean` | 1 | +402/-0 | 3 | 0.80 | yes | feat(ui): looping GIF player & overlay state controller (E3.2) |
| #39 | MERGED | `feat/e3-3-overlay-win` | 1 | +1138/-0 | 3 | 0.62 | yes | feat(ui): dark-mode native Windows Ctrl+Alt+G overlay palette (#16) |
| #50 | MERGED | `feat/e1-5-pipeline-e2e` | 1 | +400/-48 | 3 | 1.02 | yes | feat(pipeline): compose JifPipeline end-to-end (#7) |
| #51 | MERGED | `feat/e7-1-tray` | 1 | +593/-0 | 2 | 1.08 | yes | feat(ui): implement Windows system-tray daemon (E7.1) |
| #52 | MERGED | `feat/e6-2-taste-profile` | 1 | +566/-0 | 2 | 1.50 | yes | feat(taste): local-only SQLite audience TasteProfileStore |
| #53 | MERGED | `feat/e6-1-klipy-tenor` | 1 | +513/-0 | 2 | 1.75 | yes | feat(stores): add KlipyTenorStore with offline zero-socket fence (#41) |
| #54 | MERGED | `feat/e7-2-sculptor` | 1 | +356/-0 | 2 | 1.15 | yes | feat(sculptor): add ReactionSculptor and SculptDiff (E7.2) |
| #55 | MERGED | `feat/e6-3-vision-preindex` | 1 | +480/-0 | 2 | 1.78 | yes | feat(vision): background local visual pre-indexer (#43) |
| #56 | MERGED | `feat/e6-4-stash` | 1 | +363/-0 | 2 | 1.70 | yes | feat(stash): 1-Click Clipboard/URL Reaction Stash Importer (#44) |
| #57 | MERGED | `feat/e3-4-cli` | 1 | +669/-0 | 2 | 1.72 | yes | feat(cli): flagship jif CLI (E3.4) |
| #58 | MERGED | `feat/e7-3-showcase` | 1 | +780/-0 | 3 | 1.82 | yes | feat(e7.3): add self-contained HTML/Markdown showcase builder (#48) |
| #59 | MERGED | `feat/e4-2-first-proof-harness` | 1 | +606/-0 | 2 | 1.53 | yes | feat(eval): blind A/B/C first proof benchmark harness (#21) |
| #60 | MERGED | `feat/e4-3-first-proof-report` | 5 | +151/-1 | 3 | 25.23 | no | eval: First Proof benchmark report (offline_synthetic fallback) (#22) |
| #61 | MERGED | `fix/cli-epic6-7-wiring` | 1 | +204/-49 | 2 | 1.22 | yes | fix(cli): align E3.4 CLI wiring with merged Epic 6/7 APIs |
| #62 | MERGED | `feat/e3-5-overlay-verification` | 1 | +64/-0 | 1 | 0.88 | yes | docs: add live Ghost Hands overlay verification report (E3.5) |
| #63 | MERGED | `fix/still-gate-jev-token-budget` | 1 | +103/-10 | 2 | 1.32 | yes | fix(vision): normalize contact-strip images for jev-1.16.0 token budget |
| #64 | MERGED | `fix/video-judge-live-model` | 2 | +289/-16 | 2 | 2.10 | no | fix(vision): update video_judge default model to google/gemini-3.8-flash & error fallback |
| #71 | MERGED | `feat/video-judge-subscription-default` | 1 | +246/-5 | 2 | 0.65 | yes | feat(vision): default video_judge to subscription-bridged CLI backends (agy > codex > gemini > openrouter) |
| #72 | MERGED | `feat/e8-1-reply-radar` | 1 | +569/-0 | 2 | 1.05 | yes | feat(reply-radar): add privacy-safe situational ReplyRadar (#66) |
| #73 | MERGED | `feat/e8-3-vibe-match` | 1 | +401/-0 | 2 | 1.40 | yes | feat(vision): visual vibe-match (#68) |
| #74 | MERGED | `feat/e8-2-forge` | 1 | +532/-0 | 2 | 1.50 | yes | feat(forge): add pure-Pillow GIF Loop-Doctor forge (#67) |
| #75 | MERGED | `feat/e8-4-packs-exchange` | 1 | +462/-0 | 2 | 1.43 | yes | feat(packs): portable .jifpack exchange (#69) |
| #76 | MERGED | `feat/e8-5-web-studio` | 1 | +911/-0 | 2 | 1.25 | yes | feat(ui): add loopback-locked local Web Studio (E8.5, #70) |

## RSI Architectural Findings

- **Reliability:** First-pass CI green rate is **91.4%** (32 / 35) across 35 PRs (`>= #2`).
- **Velocity:** Median cycle time is **1.42 min** at **30.64 PRs/hour**, shipping **+17,654 / -131 LOC** across 85 files (41 commits, avg 1.17 commits/PR).
- **Top Retry Signal:** `other` (4), followed by `merge_conflict` (2); 0 `lint`, 0 `test`, and 0 `ci` failure taxonomy hits.
- **Experiment Integrity:** Model lock is **PASS** with 0 recorded violations across 248 checked shift cards (98 child shift cards).

### Why `gemini-helium-low` Performed at High Velocity Under a `gemini-4-neon-high` L0

1. **Tiny, strictly disjoint slices (1–3 files per PR):** Nearly every PR touched 1–3 files (`2` files was the mode across Epics 6, 7, and 8), keeping context small and reviews instant.
2. **Exact dataclass & signature specs in briefs:** Giving child builders unambiguous contracts prevented guesswork and kept `lint` / `test` failure counts at `0`.
3. **Isolated git worktrees (fixing the PR #34 collision):** The single closed-unmerged PR in the entire run (**#34**) was an early shared-tree branch collision, immediately resolved by its clean worktree replacement (**#38**, merged in `0.80 min` first-pass green). Subsequent Epics 6–8 ran cleanly in isolated worktrees.
4. **Fast 14–25s Ubuntu CI + `@cos-2` stream-merging:** Short feedback loops and disjoint stream-merging drove the `1.42 min` median cycle time and `30.64 PRs/hour` sustained throughput.

### Production Bugs Caught Only by Live End-to-End Verification (Not Unit Mocks)

1. **Cross-epic CLI signature drift (PR #61):** Live CLI execution surfaced signature mismatches between the E3.4 CLI and the merged Epic 6/7 APIs (`VisualPreIndexer`, `ReactionStash`, `TasteProfileStore`, and `JifTrayDaemon`) that passed isolated unit tests.
2. **`jev-1.16.0` `max_tokens_exceeded` on wide `1440px` contact strips (PR #63):** Real hosted vision calls rejected oversized contact strips until `still_gate` normalized contact-strip dimensions to fit the token budget.
3. **OpenRouter `google/gemini-2.5-flash:floor` 404 retirement (PR #64 → PR #71):** Live evaluation caught the retired OpenRouter model ID, driving the Founder pivot to subscription-bridged CLI defaults (`agy` > `codex` > `gemini` > `openrouter`) in PR #71.
4. **Windows HiDPI coordinate scaling:** Live Ghost Hands overlay verification (E3.5, PR #62) surfaced DPI scaling differences on real Windows displays that headless unit tests cannot observe.
5. **Wikimedia HTTP 429 rate-limiting:** Bulk image downloads triggered live HTTP 429 throttling from Wikimedia Commons.
6. **Unarchived finished-child chat accumulation:** Founder inspection caught finished child conversations remaining unarchived, prompting explicit `bus retire --archive` + `bus tidy` closeout hygiene.
