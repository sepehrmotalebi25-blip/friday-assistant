"""System-wide push-to-talk hotkey (RegisterHotKey + Qt native event filter)."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

_WM_HOTKEY = 0x0312
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000

_KEYS = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
}


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", wintypes.DWORD),
        ("pt_x", wintypes.LONG),
        ("pt_y", wintypes.LONG),
    ]


def parse_shortcut(text: str) -> tuple[int, int] | None:
    """'ctrl+alt+space' -> (modifiers, virtual key)."""
    parts = [part.strip().lower() for part in (text or "").split("+") if part.strip()]
    if not parts:
        return None
    modifiers = 0
    key = None
    for part in parts:
        if part in ("ctrl", "control"):
            modifiers |= _MOD_CONTROL
        elif part == "alt":
            modifiers |= _MOD_ALT
        elif part == "shift":
            modifiers |= _MOD_SHIFT
        elif part in ("win", "meta", "super"):
            modifiers |= _MOD_WIN
        elif len(part) == 1 and part.isalnum():
            key = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            key = 0x70 + int(part[1:]) - 1
        elif part in _KEYS:
            key = _KEYS[part]
        else:
            return None
    if key is None:
        return None
    return modifiers | _MOD_NOREPEAT, key


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, hotkey: "PushToTalkHotkey") -> None:
        super().__init__()
        self._hotkey = hotkey

    def nativeEventFilter(self, eventType, message):  # noqa: N802 - Qt naming
        try:
            if eventType in ("windows_generic_MSG", "windows_dispatcher_MSG"):
                address = int(message)
                msg = _MSG.from_address(address)
                if msg.message == _WM_HOTKEY and int(msg.wParam) == self._hotkey.hotkey_id:
                    self._hotkey.pressed.emit()
                    return True, 0
        except Exception:  # pragma: no cover - never break the event loop
            pass
        return False, 0


class PushToTalkHotkey(QObject):
    """Emits ``pressed`` when the configured combination is used anywhere."""

    pressed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.hotkey_id = 0xB1F1
        self._filter: _Filter | None = None
        self._registered = False

    @property
    def registered(self) -> bool:
        return self._registered

    def register(self, shortcut: str, app=None) -> tuple[bool, str]:
        self.unregister(app)
        parsed = parse_shortcut(shortcut)
        if parsed is None:
            return False, f"'{shortcut}' is not a combination I understand. Try ctrl+alt+space."
        modifiers, key = parsed
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, self.hotkey_id, modifiers, key):
            return False, "Windows refused that shortcut; another program may already use it."
        self._registered = True
        if app is not None:
            self._filter = _Filter(self)
            app.installNativeEventFilter(self._filter)
        return True, ""

    def unregister(self, app=None) -> None:
        if self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self.hotkey_id)
            except Exception:  # pragma: no cover
                pass
            self._registered = False
        if self._filter is not None and app is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:  # pragma: no cover
                pass
            self._filter = None
