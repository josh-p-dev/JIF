"""Windows clipboard primitives (CF_UNICODETEXT, CF_HDROP) and paste helper.

All Win32 ``ctypes.windll`` calls are strictly guarded behind
``sys.platform == "win32"`` with injectable ``backend`` adapters so every unit
test passes cleanly on Ubuntu Linux CI and Windows 11.
"""

from __future__ import annotations

import ctypes
import struct
import sys
from pathlib import Path
from typing import Any

from jif.ui.hotkey_win import Win32FocusTracker

CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
VK_CONTROL = 0x11
VK_V = 0x56
KEYEVENTF_KEYUP = 0x0002


def build_hdrop_payload(file_path: str | Path) -> bytes:
    """Build a Win32 ``CF_HDROP`` ``DROPFILES`` binary payload.

    Layout:
      - 20-byte ``DROPFILES`` header: ``pFiles=20``, ``pt=(0, 0)``, ``fNC=0``, ``fWide=1``
      - UTF-16LE encoded file path followed by a null terminator
      - Trailing double-null (2 zero bytes) to terminate the file list
    """
    resolved = str(file_path)
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    encoded_path = (resolved + "\0").encode("utf-16le")
    return header + encoded_path + b"\x00\x00"


def _set_win32_clipboard_bytes(cf_format: int, payload: bytes) -> bool:
    """Write raw bytes to the Win32 clipboard under ``cf_format``."""
    if sys.platform != "win32":
        return False
    user32 = getattr(ctypes.windll, "user32", None)
    kernel32 = getattr(ctypes.windll, "kernel32", None)
    if user32 is None or kernel32 is None:
        return False

    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        size = len(payload)
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        try:
            ctypes.memmove(ptr, payload, size)
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(cf_format, hmem):
            kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        user32.CloseClipboard()


def _send_ctrl_v_win32() -> bool:
    """Synthesize Ctrl+V on Windows via ``user32.keybd_event``."""
    if sys.platform != "win32":
        return False
    user32 = getattr(ctypes.windll, "user32", None)
    if user32 is None:
        return False
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    return True


def copy_text_to_clipboard(text: str, *, backend: Any | None = None) -> bool:
    """Copy Unicode text to the clipboard using ``CF_UNICODETEXT`` on Win32."""
    if backend is not None:
        return bool(backend.copy_text(text))
    payload = (text + "\0").encode("utf-16le")
    return _set_win32_clipboard_bytes(CF_UNICODETEXT, payload)


def copy_file_to_clipboard(file_path: str | Path, *, backend: Any | None = None) -> bool:
    """Copy a local file path to the clipboard using ``CF_HDROP`` on Win32."""
    payload = build_hdrop_payload(file_path)
    if backend is not None:
        return bool(backend.copy_file(str(file_path), payload))
    return _set_win32_clipboard_bytes(CF_HDROP, payload)


def _send_paste(*, backend: Any | None = None) -> bool:
    """Trigger Ctrl+V via injectable backend or Win32 ``keybd_event``."""
    if backend is not None:
        paste_fn = getattr(backend, "send_paste", None)
        if paste_fn is None:
            return False
        return bool(paste_fn())
    return _send_ctrl_v_win32()


def copy_clip_and_restore(
    clip_path_or_url: str,
    *,
    focus_tracker: Win32FocusTracker | None = None,
    trigger_paste: bool = False,
    backend: Any | None = None,
) -> dict[str, Any]:
    """Copy a clip file (``CF_HDROP``) or URL (``CF_UNICODETEXT``) and restore focus.

    Returns a summary dict with keys: ``mode``, ``copied``, ``restored_focus``,
    ``paste_sent``.
    """
    is_local_file = Path(clip_path_or_url).exists()
    if is_local_file:
        mode = "file"
        copied = copy_file_to_clipboard(clip_path_or_url, backend=backend)
    else:
        mode = "text"
        copied = copy_text_to_clipboard(clip_path_or_url, backend=backend)

    restored_focus = False
    if focus_tracker is not None:
        restored_focus = focus_tracker.restore_foreground()

    paste_sent = False
    if trigger_paste and copied:
        paste_sent = _send_paste(backend=backend)

    return {
        "mode": mode,
        "copied": copied,
        "restored_focus": restored_focus,
        "paste_sent": paste_sent,
    }
