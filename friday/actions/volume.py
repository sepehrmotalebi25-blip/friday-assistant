"""Volume control through the Windows Core Audio API.

The endpoint volume is reached through COM with ``ctypes`` (no extra
dependency). Every change is read back, so Friday never claims a volume change
that Windows did not actually make. When COM is unavailable the media keys are
used as a fallback for step changes only.
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_float, c_int, c_ulong, c_void_p

try:
    from ctypes import WINFUNCTYPE
except ImportError:  # non-Windows platforms; COM code is disabled there
    from ctypes import CFUNCTYPE as WINFUNCTYPE
from ctypes import wintypes

from .base import ActionResult

_IS_WINDOWS = hasattr(ctypes, "windll")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, text: str) -> "_GUID":
        value = text.strip().strip("{}").replace("-", "")
        if len(value) != 32:
            raise ValueError(f"Invalid GUID: {text}")
        raw = bytes.fromhex(value)
        guid = cls()
        # The textual form is big-endian for the first three fields; only the
        # 8 trailing bytes are stored in display order.
        guid.Data1 = int.from_bytes(raw[0:4], "big")
        guid.Data2 = int.from_bytes(raw[4:6], "big")
        guid.Data3 = int.from_bytes(raw[6:8], "big")
        for index in range(8):
            guid.Data4[index] = raw[8 + index]
        return guid


_CLSID_MM_DEVICE_ENUMERATOR = _GUID.parse("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
_IID_IMM_DEVICE_ENUMERATOR = _GUID.parse("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
_IID_IAUDIO_ENDPOINT_VOLUME = _GUID.parse("{5CDF2C82-841E-4546-9722-0CF74078229A}")

_CLSCTX_ALL = 23
_E_RENDER = 0
_E_CONSOLE = 0

_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002


def _method(pointer: c_void_p, index: int, restype, *argtypes):
    table = ctypes.cast(pointer, POINTER(POINTER(c_void_p))).contents
    prototype = WINFUNCTYPE(restype, c_void_p, *argtypes)
    return prototype(table[index])


class _Endpoint:
    """Context manager yielding the IAudioEndpointVolume interface."""

    def __init__(self) -> None:
        self._created: list[c_void_p] = []
        self.iface: c_void_p | None = None

    def __enter__(self) -> c_void_p:
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx(None, 0x2)  # apartment threaded; ignore RPC_E_CHANGED_MODE
        enumerator = c_void_p()
        hr = ole32.CoCreateInstance(
            byref(_CLSID_MM_DEVICE_ENUMERATOR),
            None,
            1,  # CLSCTX_INPROC_SERVER
            byref(_IID_IMM_DEVICE_ENUMERATOR),
            byref(enumerator),
        )
        if hr != 0 or not enumerator:
            raise OSError(f"CoCreateInstance failed (0x{hr & 0xFFFFFFFF:08X})")
        self._created.append(enumerator)

        get_endpoint = _method(
            enumerator,
            4,
            ctypes.c_long,
            c_int,
            c_int,
            POINTER(c_void_p),
        )
        device = c_void_p()
        hr = get_endpoint(enumerator, _E_RENDER, _E_CONSOLE, byref(device))
        if hr != 0 or not device:
            raise OSError(f"GetDefaultAudioEndpoint failed (0x{hr & 0xFFFFFFFF:08X})")
        self._created.append(device)

        activate = _method(
            device,
            3,
            ctypes.c_long,
            POINTER(_GUID),
            ctypes.c_uint,
            c_void_p,
            POINTER(c_void_p),
        )
        volume = c_void_p()
        hr = activate(device, byref(_IID_IAUDIO_ENDPOINT_VOLUME), _CLSCTX_ALL, None, byref(volume))
        if hr != 0 or not volume:
            raise OSError(f"Activate(IAudioEndpointVolume) failed (0x{hr & 0xFFFFFFFF:08X})")
        self._created.append(volume)
        self.iface = volume
        return volume

    def __exit__(self, *_exc) -> None:
        for pointer in reversed(self._created):
            try:
                _method(pointer, 2, c_ulong)(pointer)  # IUnknown::Release
            except Exception:  # pragma: no cover - COM teardown is best effort
                pass
        self._created.clear()
        self.iface = None


def get_volume() -> int | None:
    """Current master volume in percent, or None when unavailable."""
    if not _IS_WINDOWS:
        return None
    try:
        with _Endpoint() as iface:
            value = c_float()
            get_scalar = _method(iface, 9, ctypes.c_long, POINTER(c_float))
            if get_scalar(iface, byref(value)) != 0:
                return None
            return max(0, min(100, round(value.value * 100)))
    except (OSError, AttributeError):
        return None


def set_volume(percent: int) -> int | None:
    """Set master volume; returns the value Windows reports afterwards."""
    if not _IS_WINDOWS:
        return None
    target = max(0, min(100, int(percent)))
    try:
        with _Endpoint() as iface:
            set_scalar = _method(iface, 7, ctypes.c_long, c_float, c_void_p)
            if set_scalar(iface, c_float(target / 100.0), None) != 0:
                return None
    except (OSError, AttributeError):
        return None
    return get_volume()


def get_mute() -> bool | None:
    if not _IS_WINDOWS:
        return None
    try:
        with _Endpoint() as iface:
            muted = c_int()
            get_mute_fn = _method(iface, 15, ctypes.c_long, POINTER(c_int))
            if get_mute_fn(iface, byref(muted)) != 0:
                return None
            return bool(muted.value)
    except (OSError, AttributeError):
        return None


def set_mute(muted: bool) -> bool | None:
    if not _IS_WINDOWS:
        return None
    try:
        with _Endpoint() as iface:
            set_mute_fn = _method(iface, 14, ctypes.c_long, c_int, c_void_p)
            if set_mute_fn(iface, c_int(1 if muted else 0), None) != 0:
                return None
    except (OSError, AttributeError):
        return None
    return get_mute()


def _press_key(vk: int, times: int = 1) -> None:
    if not _IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    for _ in range(max(1, times)):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


# ------------------------------------------------------------------ actions
def action_set(percent: int) -> ActionResult:
    applied = set_volume(percent)
    if applied is None:
        return ActionResult.failure("volume_failed", detail="Core Audio endpoint volume is unavailable.")
    if abs(applied - percent) > 1:
        return ActionResult.failure(
            "volume_failed",
            detail=f"Windows reports {applied}% after asking for {percent}%.",
        )
    muted = get_mute()
    if muted:
        set_mute(False)
    return ActionResult.success("volume_set", detail=f"Volume set to {applied}%.", percent=applied)


def action_adjust(delta: int) -> ActionResult:
    current = get_volume()
    if current is None:
        if delta == 0:
            return ActionResult.failure("volume_failed", detail="Unknown volume.")
        _press_key(_VK_VOLUME_UP if delta > 0 else _VK_VOLUME_DOWN, max(1, abs(delta) // 2))
        return ActionResult(
            ok=True,
            speech_key="volume_set",
            detail="Volume endpoint unreadable; sent media keys instead.",
            speech_fields={"percent": "?"},
            data={"verified": False},
        )
    target = max(0, min(100, current + int(delta)))
    return action_set(target)


def action_mute(muted: bool) -> ActionResult:
    applied = set_mute(muted)
    if applied is None:
        if muted:
            _press_key(_VK_VOLUME_MUTE)
            return ActionResult(ok=True, speech_key="volume_muted", detail="Muted via media key.")
        return ActionResult.failure("volume_failed", detail="Mute state is unavailable.")
    if applied != muted:
        return ActionResult.failure("volume_failed", detail="Windows did not change the mute state.")
    key = "volume_muted" if applied else "volume_unmuted"
    return ActionResult.success(key, detail=f"Muted={applied}.")


def action_get() -> ActionResult:
    level = get_volume()
    if level is None:
        return ActionResult.failure("volume_failed", detail="Volume is unavailable.")
    muted = get_mute()
    detail = f"Volume {level}%" + (" (muted)" if muted else "")
    return ActionResult(
        ok=True,
        speech_key="volume_set",
        detail=detail,
        speech_fields={"percent": level},
        data={"volume": level, "muted": bool(muted)},
    )
