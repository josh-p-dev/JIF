"""Public exports for JIF's Windows overlay UI primitives and palette."""

from jif.ui.clipboard_win import (
    build_hdrop_payload,
    copy_clip_and_restore,
    copy_file_to_clipboard,
    copy_text_to_clipboard,
)
from jif.ui.gif_player import (
    DEFAULT_FRAME_DURATION_MS,
    DEFAULT_TILE_SIZE,
    MIN_FRAME_DURATION_MS,
    AnimatedGifSequence,
    DecodedFrame,
)
from jif.ui.hotkey_win import (
    GlobalHotkeyManager,
    Win32FocusTracker,
    parse_hotkey,
)
from jif.ui.overlay_win import (
    PALETTE,
    DemoClipBundle,
    OverlayAppConfig,
    OverlayController,
    OverlayWindow,
    format_why_drawer_text,
    launch_overlay,
    load_demo_clips,
)
from jif.ui.state import OverlayState, TabName

__all__ = [
    "AnimatedGifSequence",
    "DEFAULT_FRAME_DURATION_MS",
    "DEFAULT_TILE_SIZE",
    "DecodedFrame",
    "DemoClipBundle",
    "GlobalHotkeyManager",
    "MIN_FRAME_DURATION_MS",
    "OverlayAppConfig",
    "OverlayController",
    "OverlayState",
    "OverlayWindow",
    "PALETTE",
    "TabName",
    "Win32FocusTracker",
    "build_hdrop_payload",
    "copy_clip_and_restore",
    "copy_file_to_clipboard",
    "copy_text_to_clipboard",
    "format_why_drawer_text",
    "launch_overlay",
    "load_demo_clips",
    "parse_hotkey",
]
