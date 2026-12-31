# Overlay Live Ghost Hands Visual Verification Report

This report documents the live Ghost Hands hardware-input and visual verification run for the JIF Windows overlay (`E3.5`, Issue `#18`, Epic `#13`). All values are transcribed verbatim from `.ops/briefs/ghost_hands_live_receipt.json` (`schema_version`: `jif.ghost_hands_receipt.v1`).

## Target

- **Command:** `python -m jif.ui.overlay_win --demo --no-hotkey`
- **Window title:** `JIF — Find the GIF You Mean`

## Environment & Canon Law 1

| Property | Value | Notes |
| --- | --- | --- |
| `canon_law_1` | `true` | OS hardware-level input only (no synthetic bypasses) |
| `dpi_aware` | `true` | `SetProcessDpiAwareness(2)` |
| `desktop_1_protected` | `true` | User desktop remained isolated/protected |
| `seat_driver` | `fractalpus.ghost_hands.seat_runtime.NativeWindowsVirtualDesktopSeat` | Native Windows virtual desktop seat |
| Window size (DPI-aware) | `1095 x 849 px` | Reported `window_size_px`: `[1095, 849]` |
| Audit image size sent to hosted `jev-1.16.0` | `480 x 372 px` | Reported `jev_audit_image_size_px`: `[480, 372]` |

## Hardware Input Receipts & Live Pixel Deltas

| Check / Action | Receipt | Pixel Delta Ratio | Result |
| --- | --- | --- | --- |
| Live looping animation | `animation_verified_live: true` | `0.01856` | Verified live |
| Typing refinement | `search_type_blink` (`kind: text_type`) | `0.01983` | Verified live |
| Pin & Exclude chips click | `click_pin_and_exclude_chips` (`ok: true`) | `0.45145` | Verified live |
| GIPHY (Native) tab click | `click_giphy_native_tab` (`ok: true`) | `0.00355` | Verified live |
| Escape key dismissal | `dismissed_via_escape: false` | — | Not confirmed via Escape in this run (honestly noted) |

## Hosted `jev-1.16.0` Visual Audit Receipts

The downscaled `480 x 372 px` audit captures were evaluated by hosted `jev-1.16.0`. All exact call IDs, verdicts, choices, confidences, and probabilities are reported below without inflation:

### Initial Audit

- **Call ID:** `jev-7fe70c69a81c47ea`
- **Status:** `ok`
- **Verdict:** `no`

| Question | Choice | Confidence | Probabilities |
| --- | --- | --- | --- |
| `is_dark_gif_palette` | `no` | `0.02` | `{"yes": 0.49, "no": 0.51}` |
| `has_chips_and_tabs` | `no` | `0.04` | `{"yes": 0.48, "no": 0.52}` |

### GIPHY Tab Audit

- **Call ID:** `jev-20c02d1d4b42457f`
- **Status:** `ok`
- **Verdict:** `no`

| Question | Choice | Confidence | Probabilities |
| --- | --- | --- | --- |
| `shows_powered_by_giphy` | `no` | `0.12` | `{"yes": 0.44, "no": 0.56}` |

### Honest Assessment

- **What is proven:** The hardware pixel deltas confirm genuine live rendering and interactive responsiveness under OS hardware-level input (`animation_verified_live: true`, typing delta `0.01983`, Pin/Exclude chip click delta `0.45145`, GIPHY tab click delta `0.00355`).
- **What is uncertain / follow-up needed:** The hosted `jev-1.16.0` visual audit at `480 x 372 px` returned near-coin-flip probabilities (`0.49/0.51`, `0.48/0.52`, and `0.44/0.56`), and `dismissed_via_escape` was `false`. Reporting these exact numbers preserves the honesty ladder — a follow-up audit at higher capture resolution (and a dedicated Escape-dismissal check) is warranted before treating the visual verdict as high-confidence confirmation.

## Hard Privacy Rail Confirmation

- **`zero_persisted_screenshots`:** `true`
- **Git hygiene:** ZERO screenshots, PNGs, MP4s, or `.ops/captures/` artifacts were persisted or committed to git. Only `docs/OVERLAY_VERIFICATION.md` is added in this change.
