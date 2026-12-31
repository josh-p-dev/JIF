"""Windows system-tray daemon with headless fallback and hotkey wiring.

All Win32 ``ctypes.windll`` access is strictly guarded behind
``sys.platform == "win32"`` so unit tests and Linux CI execute cleanly
without any Win32 DLL dependencies.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from jif.ui.hotkey_win import GlobalHotkeyManager

DEFAULT_AUDIENCES: tuple[str, ...] = (
    "default",
    "work_slack",
    "friends_discord",
    "public_x",
)

# Win32 Shell_NotifyIcon / menu constants
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
MF_STRING = 0x00000000
MF_CHECKED = 0x00000008
MF_SEPARATOR = 0x00000800
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
TPM_RIGHTBUTTON = 0x0002
IDI_APPLICATION = 32512


@dataclass(frozen=True)
class TrayMenuAction:
    """Represents a single item in the system-tray context menu."""

    action_id: str
    label: str
    enabled: bool = True
    checked: bool = False
    separator: bool = False


@dataclass
class TrayConfig:
    """Configuration for :class:`JifTrayDaemon`."""

    tooltip: str = "JIF — Local GIF Search"
    hotkey: str = "Ctrl+Alt+G"
    enable_hotkey: bool = True
    default_audience: str = "default"
    audiences: tuple[str, ...] = field(default_factory=lambda: DEFAULT_AUDIENCES)
    icon_id: int = 1


@runtime_checkable
class TrayBackend(Protocol):
    """Protocol implemented by tray icon backends."""

    def start(
        self,
        tooltip: str,
        actions: Sequence[TrayMenuAction],
        on_action: Callable[[str], None],
    ) -> bool:
        """Install the tray icon and register the menu action callback."""
        ...

    def stop(self) -> None:
        """Remove the tray icon and release backend resources."""
        ...

    def update_menu(self, actions: Sequence[TrayMenuAction]) -> None:
        """Refresh the displayed menu items (e.g., audience checkmarks)."""
        ...

    def update_tooltip(self, tooltip: str) -> None:
        """Update the tray icon tooltip text."""
        ...


class HeadlessTrayBackend:
    """In-memory tray backend safe for Linux CI and unit tests."""

    def __init__(self) -> None:
        self.running: bool = False
        self.tooltip: str = ""
        self.actions: list[TrayMenuAction] = []
        self._on_action: Callable[[str], None] | None = None
        self.start_count: int = 0
        self.stop_count: int = 0

    def start(
        self,
        tooltip: str,
        actions: Sequence[TrayMenuAction],
        on_action: Callable[[str], None],
    ) -> bool:
        self.tooltip = tooltip
        self.actions = list(actions)
        self._on_action = on_action
        self.running = True
        self.start_count += 1
        return True

    def stop(self) -> None:
        if not self.running:
            return
        self.running = False
        self._on_action = None
        self.stop_count += 1

    def update_menu(self, actions: Sequence[TrayMenuAction]) -> None:
        self.actions = list(actions)

    def update_tooltip(self, tooltip: str) -> None:
        self.tooltip = tooltip

    def simulate_action(self, action_id: str) -> bool:
        """Dispatch a menu action as if clicked by the user."""
        if not self.running or self._on_action is None:
            return False
        self._on_action(action_id)
        return True


def _get_win32_dlls() -> tuple[Any, Any] | tuple[None, None]:
    """Return ``(shell32, user32)`` on Windows, else ``(None, None)``."""
    if sys.platform != "win32":
        return None, None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None, None
    return getattr(windll, "shell32", None), getattr(windll, "user32", None)


class Win32TrayBackend:
    """Win32 system-tray backend using ``NOTIFYICONDATAW`` and popup menus.

    All ``ctypes.windll`` access is strictly guarded behind
    ``sys.platform == "win32"``. Injectable ``shell32`` / ``user32`` adapters
    are supported for testing without touching OS APIs.
    """

    def __init__(
        self,
        *,
        icon_id: int = 1,
        hwnd: int | None = None,
        shell32: Any | None = None,
        user32: Any | None = None,
    ) -> None:
        self.icon_id = icon_id
        self.hwnd = hwnd
        self._shell32 = shell32
        self._user32 = user32
        self.running: bool = False
        self.tooltip: str = ""
        self.actions: list[TrayMenuAction] = []
        self._on_action: Callable[[str], None] | None = None
        self._nid: Any | None = None

    def _dlls(self) -> tuple[Any | None, Any | None]:
        if self._shell32 is not None or self._user32 is not None:
            return self._shell32, self._user32
        return _get_win32_dlls()

    def _build_notify_icon_data(self, tooltip: str, user32: Any | None) -> Any | None:
        if sys.platform != "win32":
            return None
        from ctypes import wintypes

        class _NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
            ]

        hicon = None
        if user32 is not None:
            load_icon = getattr(user32, "LoadIconW", None)
            if load_icon is not None:
                hicon = load_icon(None, IDI_APPLICATION)

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = self.icon_id
        nid.uFlags = NIF_MESSAGE | NIF_TIP | (NIF_ICON if hicon else 0)
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon
        nid.szTip = tooltip[:127]
        return nid

    def start(
        self,
        tooltip: str,
        actions: Sequence[TrayMenuAction],
        on_action: Callable[[str], None],
    ) -> bool:
        shell32, user32 = self._dlls()
        if shell32 is None or user32 is None:
            return False
        notify = getattr(shell32, "Shell_NotifyIconW", None)
        if notify is None:
            return False

        self.tooltip = tooltip
        self.actions = list(actions)
        self._on_action = on_action
        nid = self._build_notify_icon_data(tooltip, user32)
        if nid is None:
            return False
        self._nid = nid
        ok = bool(notify(NIM_ADD, ctypes.byref(nid)))
        self.running = ok
        return ok

    def stop(self) -> None:
        if not self.running:
            return
        shell32, _ = self._dlls()
        if shell32 is not None and self._nid is not None:
            notify = getattr(shell32, "Shell_NotifyIconW", None)
            if notify is not None:
                notify(NIM_DELETE, ctypes.byref(self._nid))
        self._nid = None
        self._on_action = None
        self.running = False

    def update_menu(self, actions: Sequence[TrayMenuAction]) -> None:
        self.actions = list(actions)

    def update_tooltip(self, tooltip: str) -> None:
        self.tooltip = tooltip
        if not self.running or self._nid is None:
            return
        shell32, _ = self._dlls()
        if shell32 is None:
            return
        notify = getattr(shell32, "Shell_NotifyIconW", None)
        if notify is None:
            return
        self._nid.szTip = tooltip[:127]
        notify(NIM_MODIFY, ctypes.byref(self._nid))

    def show_popup_menu(self, x: int = 0, y: int = 0) -> str | None:
        """Build and show a native Win32 popup menu; returns selected action ID."""
        if not self.running:
            return None
        _, user32 = self._dlls()
        if user32 is None:
            return None
        create_menu = getattr(user32, "CreatePopupMenu", None)
        append_menu = getattr(user32, "AppendMenuW", None)
        track_menu = getattr(user32, "TrackPopupMenu", None)
        destroy_menu = getattr(user32, "DestroyMenu", None)
        if not all((create_menu, append_menu, track_menu, destroy_menu)):
            return None

        hmenu = create_menu()
        if not hmenu:
            return None
        id_to_action: dict[int, str] = {}
        try:
            for idx, action in enumerate(self.actions, start=1):
                if action.separator:
                    append_menu(hmenu, MF_SEPARATOR, 0, None)
                    continue
                flags = MF_STRING | (MF_CHECKED if action.checked else 0)
                append_menu(hmenu, flags, idx, action.label)
                id_to_action[idx] = action.action_id
            flags = TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            selected = int(track_menu(hmenu, flags, x, y, 0, self.hwnd, None) or 0)
        finally:
            destroy_menu(hmenu)

        action_id = id_to_action.get(selected)
        if action_id is not None and self._on_action is not None:
            self._on_action(action_id)
        return action_id


def _audience_label(audience: str) -> str:
    return f"Audience: {audience}"


class JifTrayDaemon:
    """High-level JIF system-tray daemon with audience switching and hotkey wiring."""

    def __init__(
        self,
        config: TrayConfig | None = None,
        *,
        backend: TrayBackend | None = None,
        hotkey_manager: GlobalHotkeyManager | None = None,
        on_open_overlay: Callable[[], None] | None = None,
        on_audience_change: Callable[[str], None] | None = None,
        on_save_clipboard_gif: Callable[[], None] | None = None,
        on_index_local_folder: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self.config = config or TrayConfig()
        self.backend: TrayBackend = (
            backend if backend is not None else HeadlessTrayBackend()
        )
        self.current_audience: str = self.config.default_audience
        self._running: bool = False
        self._on_open_overlay = on_open_overlay
        self._on_audience_change = on_audience_change
        self._on_save_clipboard_gif = on_save_clipboard_gif
        self._on_index_local_folder = on_index_local_folder
        self._on_quit = on_quit
        self.hotkey_manager: GlobalHotkeyManager | None = hotkey_manager

    @property
    def running(self) -> bool:
        """Whether the tray daemon is currently running."""
        return self._running

    def build_menu_actions(self) -> list[TrayMenuAction]:
        """Build the current tray menu action list."""
        actions: list[TrayMenuAction] = [
            TrayMenuAction(
                action_id="open_overlay",
                label=f"Open Overlay ({self.config.hotkey})",
            ),
            TrayMenuAction(action_id="sep:audience", label="", separator=True),
        ]
        for audience in self.config.audiences:
            actions.append(
                TrayMenuAction(
                    action_id=f"audience:{audience}",
                    label=_audience_label(audience),
                    checked=(audience == self.current_audience),
                )
            )
        actions.extend(
            [
                TrayMenuAction(action_id="sep:tools", label="", separator=True),
                TrayMenuAction(
                    action_id="save_clipboard_gif",
                    label="Save Clipboard GIF",
                ),
                TrayMenuAction(
                    action_id="index_local_folder",
                    label="Index Local Folder",
                ),
                TrayMenuAction(action_id="sep:quit", label="", separator=True),
                TrayMenuAction(action_id="quit", label="Quit JIF"),
            ]
        )
        return actions

    def start(self) -> bool:
        """Start the tray backend and optionally register the global hotkey."""
        if self._running:
            return True
        ok = self.backend.start(
            self.config.tooltip,
            self.build_menu_actions(),
            self.trigger_action,
        )
        if not ok:
            return False
        self._running = True

        if self.config.enable_hotkey:
            if self.hotkey_manager is None:
                self.hotkey_manager = GlobalHotkeyManager(
                    hotkey=self.config.hotkey,
                    on_hotkey=self._handle_hotkey,
                )
            else:
                self.hotkey_manager.on_hotkey = self._handle_hotkey
            self.hotkey_manager.start()

        return True

    def stop(self) -> None:
        """Stop the global hotkey manager (if active) and tear down the tray backend."""
        if self.hotkey_manager is not None:
            self.hotkey_manager.stop()
        if self._running:
            self.backend.stop()
            self._running = False

    def _handle_hotkey(self) -> None:
        self.trigger_action("open_overlay")

    def set_audience(self, audience: str) -> bool:
        """Switch the active audience profile and refresh menu checkmarks."""
        if audience not in self.config.audiences:
            return False
        self.current_audience = audience
        self.backend.update_menu(self.build_menu_actions())
        if self._on_audience_change is not None:
            self._on_audience_change(audience)
        return True

    def trigger_action(self, action_id: str) -> bool:
        """Dispatch a tray action by ID."""
        if action_id == "open_overlay":
            if self._on_open_overlay is not None:
                self._on_open_overlay()
            return True
        if action_id.startswith("audience:"):
            audience = action_id.split(":", 1)[1]
            return self.set_audience(audience)
        if action_id == "save_clipboard_gif":
            if self._on_save_clipboard_gif is not None:
                self._on_save_clipboard_gif()
            return True
        if action_id == "index_local_folder":
            if self._on_index_local_folder is not None:
                self._on_index_local_folder()
            return True
        if action_id == "quit":
            if self._on_quit is not None:
                self._on_quit()
            self.stop()
            return True
        return False
