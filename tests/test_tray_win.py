"""Unit tests for the Windows system-tray daemon and headless fallback."""

from __future__ import annotations

from jif.ui.hotkey_win import GlobalHotkeyManager
from jif.ui.tray_win import (
    HeadlessTrayBackend,
    JifTrayDaemon,
    TrayBackend,
    TrayConfig,
    Win32TrayBackend,
)


def test_headless_backend_satisfies_protocol() -> None:
    backend = HeadlessTrayBackend()
    assert isinstance(backend, TrayBackend)


def test_lifecycle_start_stop() -> None:
    backend = HeadlessTrayBackend()
    daemon = JifTrayDaemon(
        TrayConfig(enable_hotkey=False),
        backend=backend,
    )
    assert not daemon.running
    assert daemon.start() is True
    assert daemon.running
    assert backend.running
    assert backend.start_count == 1

    # Idempotent start
    assert daemon.start() is True
    assert backend.start_count == 1

    daemon.stop()
    assert not daemon.running
    assert not backend.running
    assert backend.stop_count == 1

    # Idempotent stop
    daemon.stop()
    assert backend.stop_count == 1


def test_menu_actions_and_dispatch() -> None:
    events: list[str] = []
    backend = HeadlessTrayBackend()
    daemon = JifTrayDaemon(
        TrayConfig(enable_hotkey=False),
        backend=backend,
        on_open_overlay=lambda: events.append("open_overlay"),
        on_audience_change=lambda aud: events.append(f"audience:{aud}"),
        on_save_clipboard_gif=lambda: events.append("save_clipboard_gif"),
        on_index_local_folder=lambda: events.append("index_local_folder"),
        on_quit=lambda: events.append("quit"),
    )
    assert daemon.start() is True

    action_ids = {a.action_id for a in backend.actions if not a.separator}
    assert {
        "open_overlay",
        "audience:default",
        "audience:work_slack",
        "audience:friends_discord",
        "audience:public_x",
        "save_clipboard_gif",
        "index_local_folder",
        "quit",
    }.issubset(action_ids)

    assert backend.simulate_action("open_overlay") is True
    assert backend.simulate_action("save_clipboard_gif") is True
    assert backend.simulate_action("index_local_folder") is True
    assert daemon.trigger_action("unknown_action") is False
    assert backend.simulate_action("quit") is True
    assert not daemon.running

    assert events == [
        "open_overlay",
        "save_clipboard_gif",
        "index_local_folder",
        "quit",
    ]


def test_audience_switching_updates_checkmarks() -> None:
    switched: list[str] = []
    backend = HeadlessTrayBackend()
    daemon = JifTrayDaemon(
        TrayConfig(enable_hotkey=False),
        backend=backend,
        on_audience_change=switched.append,
    )
    daemon.start()

    assert daemon.current_audience == "default"
    assert daemon.set_audience("work_slack") is True
    assert daemon.current_audience == "work_slack"
    assert switched == ["work_slack"]

    checked = {a.action_id for a in backend.actions if a.checked}
    assert checked == {"audience:work_slack"}

    assert daemon.trigger_action("audience:public_x") is True
    assert daemon.current_audience == "public_x"
    assert switched == ["work_slack", "public_x"]
    assert daemon.set_audience("nonexistent") is False


def test_hotkey_wiring() -> None:
    opened: list[bool] = []

    class _FakeHotkeyAPI:
        def __init__(self) -> None:
            self.registered = 0
            self.unregistered = 0

        def RegisterHotKey(self, hwnd, hid, mods, vk):  # noqa: N802
            self.registered += 1
            return True

        def UnregisterHotKey(self, hwnd, hid):  # noqa: N802
            self.unregistered += 1
            return True

        def PeekMessageW(self, msg, hwnd, lo, hi, remove):  # noqa: N802
            return False

    fake_api = _FakeHotkeyAPI()
    hotkey_mgr = GlobalHotkeyManager(hotkey="Ctrl+Alt+G", win32_api=fake_api)
    daemon = JifTrayDaemon(
        TrayConfig(enable_hotkey=True),
        backend=HeadlessTrayBackend(),
        hotkey_manager=hotkey_mgr,
        on_open_overlay=lambda: opened.append(True),
    )

    assert daemon.start() is True
    assert fake_api.registered == 1
    assert hotkey_mgr.on_hotkey is not None
    hotkey_mgr.on_hotkey()
    assert opened == [True]

    daemon.stop()
    assert fake_api.unregistered == 1


def test_win32_backend_headless_without_dlls(monkeypatch) -> None:
    monkeypatch.setattr("jif.ui.tray_win.sys.platform", "linux")
    backend = Win32TrayBackend()
    assert backend.start("JIF", [], lambda _: None) is False
    assert backend.running is False
    assert backend.show_popup_menu() is None
    backend.stop()
