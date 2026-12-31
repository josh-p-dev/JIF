"""Cross-platform unit tests for Windows hotkey and clipboard primitives."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

import pytest

from jif.ui.clipboard_win import (
    build_hdrop_payload,
    copy_clip_and_restore,
    copy_file_to_clipboard,
    copy_text_to_clipboard,
)
from jif.ui.hotkey_win import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    VK_G,
    WM_HOTKEY,
    GlobalHotkeyManager,
    Win32FocusTracker,
    parse_hotkey,
)


class _FakeWin32API:
    def __init__(self, *, fg_hwnd: int = 12345) -> None:
        self.fg_hwnd = fg_hwnd
        self.restored: list[int] = []
        self.registered: list[tuple[Any, int, int, int]] = []
        self.unregistered: list[tuple[Any, int]] = []
        self.messages: list[int] = []

    def GetForegroundWindow(self) -> int:
        return self.fg_hwnd

    def SetForegroundWindow(self, hwnd: int) -> bool:
        self.restored.append(hwnd)
        return True

    def RegisterHotKey(self, hwnd: Any, hotkey_id: int, modifiers: int, vk: int) -> bool:
        self.registered.append((hwnd, hotkey_id, modifiers, vk))
        return True

    def UnregisterHotKey(self, hwnd: Any, hotkey_id: int) -> bool:
        self.unregistered.append((hwnd, hotkey_id))
        return True

    def PeekMessageW(self, msg: Any, _hwnd: Any, _min: int, _max: int, _remove: int) -> bool:
        if not self.messages:
            return False
        msg.message = self.messages.pop(0)
        return True


class _FakeClipboardBackend:
    def __init__(self) -> None:
        self.text_calls: list[str] = []
        self.file_calls: list[tuple[str, bytes]] = []
        self.paste_calls: int = 0

    def copy_text(self, text: str) -> bool:
        self.text_calls.append(text)
        return True

    def copy_file(self, path: str, payload: bytes) -> bool:
        self.file_calls.append((path, payload))
        return True

    def send_paste(self) -> bool:
        self.paste_calls += 1
        return True


def test_parse_hotkey_valid_combos() -> None:
    assert parse_hotkey("Ctrl+Alt+G") == (MOD_CONTROL | MOD_ALT, VK_G)
    assert parse_hotkey("control+shift+a") == (MOD_CONTROL | MOD_SHIFT, ord("A"))
    assert parse_hotkey("Alt+9") == (MOD_ALT, ord("9"))
    assert parse_hotkey("Ctrl+F1") == (MOD_CONTROL, 0x70)
    assert parse_hotkey("Shift+F12") == (MOD_SHIFT, 0x7B)


@pytest.mark.parametrize(
    "bad_spec",
    [
        "",
        "   ",
        "G",
        "Ctrl+",
        "+G",
        "Super+G",
        "Ctrl+Alt+SPACE",
        "Ctrl+F13",
    ],
)
def test_parse_hotkey_invalid_specs(bad_spec: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(bad_spec)


def test_focus_tracker_capture_and_restore() -> None:
    api = _FakeWin32API(fg_hwnd=9876)
    tracker = Win32FocusTracker(win32_api=api)

    assert tracker.restore_foreground() is False
    assert tracker.capture_foreground() == 9876
    assert tracker.previous_hwnd == 9876
    assert tracker.restore_foreground() is True
    assert api.restored == [9876]


def test_global_hotkey_manager_context_and_pump() -> None:
    api = _FakeWin32API()
    fired: list[str] = []

    with GlobalHotkeyManager(
        "Ctrl+Alt+G",
        on_hotkey=lambda: fired.append("hit"),
        hotkey_id=42,
        win32_api=api,
    ) as manager:
        assert manager.registered is True
        assert api.registered == [(None, 42, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_G)]
        api.messages.append(WM_HOTKEY)
        assert manager.pump_once() is True
        assert fired == ["hit"]
        assert manager.pump_once() is False

    assert manager.registered is False
    assert api.unregistered == [(None, 42)]


def test_build_hdrop_payload_structure() -> None:
    sample = Path("C:/clips/reaction.gif")
    payload = build_hdrop_payload(sample)
    p_files, pt_x, pt_y, f_nc, f_wide = struct.unpack("<IiiII", payload[:20])
    assert (p_files, pt_x, pt_y, f_nc, f_wide) == (20, 0, 0, 0, 1)
    assert payload[20:] == (str(sample) + "\0").encode("utf-16le") + b"\x00\x00"


def test_copy_text_and_file_with_backend(tmp_path: Path) -> None:
    backend = _FakeClipboardBackend()
    gif_file = tmp_path / "demo.gif"
    gif_file.write_bytes(b"GIF89a")

    assert copy_text_to_clipboard("https://example.com/demo.gif", backend=backend) is True
    assert backend.text_calls == ["https://example.com/demo.gif"]

    assert copy_file_to_clipboard(gif_file, backend=backend) is True
    assert len(backend.file_calls) == 1
    assert backend.file_calls[0][0] == str(gif_file)
    assert backend.file_calls[0][1] == build_hdrop_payload(gif_file)


def test_copy_clip_and_restore_file_and_url(tmp_path: Path) -> None:
    backend = _FakeClipboardBackend()
    api = _FakeWin32API(fg_hwnd=555)
    tracker = Win32FocusTracker(win32_api=api)
    tracker.capture_foreground()

    gif_file = tmp_path / "local.gif"
    gif_file.write_bytes(b"GIF89a")

    file_result = copy_clip_and_restore(
        str(gif_file),
        focus_tracker=tracker,
        trigger_paste=True,
        backend=backend,
    )
    assert file_result == {
        "mode": "file",
        "copied": True,
        "restored_focus": True,
        "paste_sent": True,
    }

    url_result = copy_clip_and_restore(
        "https://media.example.com/reaction.gif",
        focus_tracker=tracker,
        trigger_paste=False,
        backend=backend,
    )
    assert url_result == {
        "mode": "text",
        "copied": True,
        "restored_focus": True,
        "paste_sent": False,
    }
    assert api.restored == [555, 555]
    assert backend.paste_calls == 1
