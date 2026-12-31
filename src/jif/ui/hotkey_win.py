"""Windows global hotkey registration and foreground focus tracking primitives.

All Win32 ``ctypes.windll`` access is strictly guarded behind
``sys.platform == "win32"`` and supports injectable ``win32_api`` adapters so
unit tests run cleanly on both Ubuntu Linux CI and Windows 11.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable
from typing import Any

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_G = 0x47
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_REMOVE = 0x0001

_MODIFIER_MAP: dict[str, int] = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
}


def parse_hotkey(spec: str = "Ctrl+Alt+G") -> tuple[int, int]:
    """Parse a hotkey specification string into ``(modifiers, vk_code)``.

    Supported modifiers: ``Ctrl`` / ``Control``, ``Alt``, ``Shift``.
    Supported keys: ``A-Z``, ``0-9``, ``F1-F12``.

    Raises:
        ValueError: If the specification is empty, has no key, or contains
            unknown modifier/key tokens.
    """
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("Hotkey spec must be a non-empty string.")

    raw_tokens = [tok.strip() for tok in spec.split("+")]
    if any(not tok for tok in raw_tokens):
        raise ValueError(f"Invalid empty token in hotkey spec: {spec!r}")

    if len(raw_tokens) < 2:
        raise ValueError(
            f"Hotkey spec must include at least one modifier and one key: {spec!r}"
        )

    modifiers = 0
    for token in raw_tokens[:-1]:
        mod = _MODIFIER_MAP.get(token.lower())
        if mod is None:
            raise ValueError(f"Unknown hotkey modifier: {token!r}")
        modifiers |= mod

    key = raw_tokens[-1].upper()
    vk_code = _parse_virtual_key(key)
    return modifiers, vk_code


def _parse_virtual_key(key: str) -> int:
    """Convert a normalized uppercase key token into a Win32 virtual key code."""
    if len(key) == 1 and "A" <= key <= "Z":
        return ord(key)
    if len(key) == 1 and "0" <= key <= "9":
        return ord(key)
    if key.startswith("F") and key[1:].isdigit():
        fn = int(key[1:])
        if 1 <= fn <= 12:
            return 0x6F + fn  # VK_F1 is 0x70
    raise ValueError(f"Unsupported hotkey key token: {key!r}")


def _get_default_user32() -> Any | None:
    """Return ``ctypes.windll.user32`` on Windows, else ``None``."""
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "user32", None) if windll is not None else None


class Win32FocusTracker:
    """Tracks and restores the previously focused Win32 foreground window."""

    def __init__(self, win32_api: Any | None = None) -> None:
        self._win32_api = win32_api
        self.previous_hwnd: int | None = None

    def _api(self) -> Any | None:
        if self._win32_api is not None:
            return self._win32_api
        return _get_default_user32()

    def capture_foreground(self) -> int | None:
        """Capture and store the current foreground window handle."""
        api = self._api()
        if api is None:
            return None
        getter = getattr(api, "GetForegroundWindow", None)
        if getter is None:
            return None
        hwnd = getter()
        self.previous_hwnd = int(hwnd) if hwnd else None
        return self.previous_hwnd

    def restore_foreground(self) -> bool:
        """Restore focus to ``previous_hwnd`` if available and supported."""
        if not self.previous_hwnd:
            return False
        api = self._api()
        if api is None:
            return False
        setter = getattr(api, "SetForegroundWindow", None)
        if setter is None:
            return False
        return bool(setter(self.previous_hwnd))


class GlobalHotkeyManager:
    """Manage registration and stoppable message pumping for a global hotkey."""

    def __init__(
        self,
        hotkey: str = "Ctrl+Alt+G",
        on_hotkey: Callable[[], None] | None = None,
        *,
        hotkey_id: int = 1,
        win32_api: Any | None = None,
        norepeat: bool = True,
    ) -> None:
        self.hotkey = hotkey
        self.modifiers, self.vk_code = parse_hotkey(hotkey)
        if norepeat:
            self.modifiers |= MOD_NOREPEAT
        self.on_hotkey = on_hotkey
        self.hotkey_id = hotkey_id
        self._win32_api = win32_api
        self._registered = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def registered(self) -> bool:
        """Whether the hotkey is currently registered."""
        return self._registered

    def _api(self) -> Any | None:
        if self._win32_api is not None:
            return self._win32_api
        return _get_default_user32()

    def register(self) -> bool:
        """Register the configured global hotkey."""
        if self._registered:
            return True
        api = self._api()
        if api is None:
            return False
        register_fn = getattr(api, "RegisterHotKey", None)
        if register_fn is None:
            return False
        ok = bool(register_fn(None, self.hotkey_id, self.modifiers, self.vk_code))
        self._registered = ok
        return ok

    def unregister(self) -> bool:
        """Unregister the configured global hotkey if registered."""
        if not self._registered:
            return False
        api = self._api()
        if api is None:
            self._registered = False
            return False
        unregister_fn = getattr(api, "UnregisterHotKey", None)
        if unregister_fn is None:
            self._registered = False
            return False
        ok = bool(unregister_fn(None, self.hotkey_id))
        self._registered = False
        return ok

    def pump_once(self) -> bool:
        """Pump a single Win32 message if available; returns True if hotkey fired."""
        api = self._api()
        if api is None:
            return False
        peek_fn = getattr(api, "PeekMessageW", None)
        if peek_fn is None:
            return False

        msg = _create_msg_buffer()
        if not peek_fn(msg, None, 0, 0, PM_REMOVE):
            return False
        msg_id = getattr(msg, "message", None)
        if msg_id == WM_HOTKEY and self.on_hotkey is not None:
            self.on_hotkey()
            return True
        return False

    def start(self, *, poll_interval: float = 0.02) -> bool:
        """Register the hotkey and start a stoppable background message loop."""
        if not self.register():
            return False
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                self.pump_once()
                self._stop_event.wait(poll_interval)

        self._thread = threading.Thread(
            target=_loop,
            name=f"jif-hotkey-{self.hotkey_id}",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self, *, timeout: float = 1.0) -> None:
        """Stop the message loop thread and unregister the hotkey."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        self.unregister()

    def __enter__(self) -> GlobalHotkeyManager:
        self.register()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class _FallbackMsg:
    """Minimal message container used when running without Win32 ctypes structures."""

    def __init__(self) -> None:
        self.message = 0
        self.wParam = 0
        self.lParam = 0


def _create_msg_buffer() -> Any:
    """Return a Win32 ``MSG`` ctypes structure on Windows, else a stub object."""
    if sys.platform != "win32":
        return _FallbackMsg()
    from ctypes import wintypes

    return wintypes.MSG()
