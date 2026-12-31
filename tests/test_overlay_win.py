"""Tests for the dark-mode JIF overlay palette and headless controller."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import jif.ui as jif_ui
from jif.stores.base import StorePermissionError
from jif.ui.overlay_win import (
    OverlayAppConfig,
    OverlayController,
    OverlayWindow,
    TclError,
    format_why_drawer_text,
    load_demo_clips,
    tk,
)


def test_overlay_app_config_defaults() -> None:
    cfg = OverlayAppConfig()
    assert cfg.title == "JIF — Find the GIF You Mean"
    assert cfg.hotkey == "Ctrl+Alt+G"
    assert cfg.columns == 3
    assert cfg.rows == 2
    assert cfg.register_hotkey is True
    assert cfg.palette["bg"] == "#12141a"
    assert cfg.palette["accent"] == "#6c8cff"


def test_load_demo_clips_isolated_and_animated() -> None:
    bundle = load_demo_clips()
    try:
        assert len(bundle.blended) == 6
        assert len(bundle.giphy_native) == 2
        assert all(not c.store_id.startswith("giphy") for c in bundle.blended)
        assert all(c.store_id == "giphy_native" for c in bundle.giphy_native)
        assert all(c.attribution == "Powered by GIPHY" for c in bundle.giphy_native)
        assert all(c.url_or_path and Path(c.url_or_path).exists() for c in bundle.blended)
    finally:
        if bundle.temp_dir and bundle.temp_dir.exists():
            shutil.rmtree(bundle.temp_dir, ignore_errors=True)


def test_format_why_drawer_text() -> None:
    bundle = load_demo_clips()
    try:
        clip = bundle.blended[0]
        text = format_why_drawer_text(clip)
        assert clip.title in text
        assert "Scoring:" in text
        assert "Rubric:" in text
        assert "Temporal verdict:" in text
        assert "License:" in text
        assert "Attribution:" in text
    finally:
        if bundle.temp_dir and bundle.temp_dir.exists():
            shutil.rmtree(bundle.temp_dir, ignore_errors=True)


def test_headless_controller_actions() -> None:
    bundle = load_demo_clips()
    try:
        ctrl = OverlayController()
        assert ctrl.load_results(bundle.blended, bundle.giphy_native) is True
        assert len(ctrl.state.visible_clips()) == 6

        # Strict GIPHY isolation: mixing giphy into blended raises
        with pytest.raises(StorePermissionError):
            ctrl.load_results([bundle.giphy_native[0]], [])

        # Query change barge-in refinement
        tok1 = ctrl.on_query_change("blink")
        assert tok1 > 0
        assert len(ctrl.state.visible_clips()) == 1
        assert ctrl.state.visible_clips()[0].clip_id == "demo_slow_blink"

        ctrl.on_query_change("")
        assert len(ctrl.state.visible_clips()) == 6

        # Pin expression + active chips
        rev_before = ctrl.revision
        ctrl.pin_expression("demo_slow_blink")
        assert ctrl.revision > rev_before
        assert any("Pinned:" in chip for chip in ctrl.active_chips())

        # Exclude text_overlay toggle
        assert ctrl.toggle_exclude_text_overlay() is True
        assert len(ctrl.state.visible_clips()) == 5
        assert any("Exclude: text_overlay" in chip for chip in ctrl.active_chips())

        # Undo restores previous state
        ctrl.undo()
        assert len(ctrl.state.visible_clips()) == 6

        # Tab switch shows strictly isolated GIPHY native clips
        ctrl.switch_tab("giphy_native")
        visible_giphy = ctrl.state.visible_clips()
        assert len(visible_giphy) == 2
        assert all(c.store_id == "giphy_native" for c in visible_giphy)

        # Why drawer toggle
        assert ctrl.toggle_why_drawer("demo_chef_kiss") is True
        assert "Chef Kiss Approval" in ctrl.selected_why_text()
        assert ctrl.toggle_why_drawer() is False
    finally:
        if bundle.temp_dir and bundle.temp_dir.exists():
            shutil.rmtree(bundle.temp_dir, ignore_errors=True)


def test_jif_ui_package_exports() -> None:
    expected = [
        "GlobalHotkeyManager",
        "Win32FocusTracker",
        "copy_clip_and_restore",
        "AnimatedGifSequence",
        "OverlayState",
        "OverlayAppConfig",
        "OverlayController",
        "OverlayWindow",
        "load_demo_clips",
        "format_why_drawer_text",
        "launch_overlay",
    ]
    for name in expected:
        assert hasattr(jif_ui, name), f"Missing export: {name}"


@pytest.mark.skipif(tk is None, reason="tkinter not installed")
def test_overlay_window_smoke_headless_safe() -> None:
    bundle = load_demo_clips()
    try:
        try:
            root = tk.Tk()
            root.withdraw()
        except TclError:
            pytest.skip("No display available for Tk smoke test")
        ctrl = OverlayController(config=OverlayAppConfig(register_hotkey=False))
        ctrl.load_results(bundle.blended, bundle.giphy_native)
        win = OverlayWindow(ctrl, root=root)
        win.close()
    finally:
        if bundle.temp_dir and bundle.temp_dir.exists():
            shutil.rmtree(bundle.temp_dir, ignore_errors=True)
