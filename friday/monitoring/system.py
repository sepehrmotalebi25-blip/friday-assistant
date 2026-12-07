"""CPU, memory, battery and disk measurements.

psutil is used when it is installed, otherwise the same numbers come straight
from the Win32 API so Friday still works in a minimal environment. A metric that
cannot be measured is reported as ``None`` and shown as "Unavailable" - never
guessed.
"""
from __future__ import annotations

import ctypes
import shutil
from ctypes import wintypes
from pathlib import Path
from typing import Any

try:  # optional, preferred when present
    import psutil  # type: ignore
except Exception:  # pragma: no cover - depends on the machine
    psutil = None


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


_IS_WINDOWS = hasattr(ctypes, "windll")
_GB = float(1024**3)


def _filetime_value(value: _FILETIME) -> int:
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


class SystemMonitor:
    """Samples CPU/RAM/battery/disk on demand."""

    def __init__(self) -> None:
        self._prev_times: tuple[int, int, int] | None = None
        self.backend = "psutil" if psutil is not None else "win32"

    # ------------------------------------------------------------------ CPU
    def cpu_percent(self) -> float | None:
        if psutil is not None:
            try:
                value = psutil.cpu_percent(interval=None)
                return float(value)
            except Exception:  # pragma: no cover
                pass
        if not _IS_WINDOWS:
            return None
        kernel32 = ctypes.windll.kernel32
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        if not kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        current = (_filetime_value(idle), _filetime_value(kernel), _filetime_value(user))
        previous = self._prev_times
        self._prev_times = current
        if previous is None:
            return None
        idle_delta = current[0] - previous[0]
        total_delta = (current[1] - previous[1]) + (current[2] - previous[2])
        if total_delta <= 0:
            return None
        usage = 100.0 * (1.0 - idle_delta / total_delta)
        return max(0.0, min(100.0, usage))

    # ------------------------------------------------------------------ RAM
    def memory(self) -> dict[str, Any]:
        if psutil is not None:
            try:
                vm = psutil.virtual_memory()
                return {
                    "ram_percent": float(vm.percent),
                    "ram_total_gb": round(vm.total / _GB, 1),
                    "ram_used_gb": round((vm.total - vm.available) / _GB, 1),
                }
            except Exception:  # pragma: no cover
                pass
        if not _IS_WINDOWS:
            return {"ram_percent": None, "ram_total_gb": None, "ram_used_gb": None}
        status = _MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {"ram_percent": None, "ram_total_gb": None, "ram_used_gb": None}
        total = float(status.ullTotalPhys)
        used = total - float(status.ullAvailPhys)
        return {
            "ram_percent": float(status.dwMemoryLoad),
            "ram_total_gb": round(total / _GB, 1),
            "ram_used_gb": round(used / _GB, 1),
        }

    # -------------------------------------------------------------- battery
    def battery(self) -> dict[str, Any]:
        if psutil is not None:
            try:
                battery = psutil.sensors_battery()
                if battery is None:
                    return {"battery_percent": None, "battery_charging": False, "on_ac": None}
                return {
                    "battery_percent": int(battery.percent),
                    "battery_charging": bool(battery.power_plugged),
                    "on_ac": bool(battery.power_plugged),
                }
            except Exception:  # pragma: no cover
                pass
        if not _IS_WINDOWS:
            return {"battery_percent": None, "battery_charging": False, "on_ac": None}
        status = _SYSTEM_POWER_STATUS()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return {"battery_percent": None, "battery_charging": False, "on_ac": None}
        percent = int(status.BatteryLifePercent)
        if percent == 255 or status.BatteryFlag == 128:
            return {"battery_percent": None, "battery_charging": False, "on_ac": None}
        on_ac = status.ACLineStatus == 1
        return {
            "battery_percent": percent,
            "battery_charging": on_ac,
            "on_ac": on_ac,
        }

    # ----------------------------------------------------------------- disk
    def disk(self) -> dict[str, Any]:
        drive = Path("C:\\") if _IS_WINDOWS else Path("/")
        try:
            if psutil is not None:
                usage = psutil.disk_usage(str(drive))
                free_percent = 100.0 * usage.free / usage.total if usage.total else None
                free_gb = round(usage.free / _GB, 1)
            else:
                free, total = _disk_space(drive)
                if not total:
                    return {"disk_percent_free": None, "disk_free_gb": None, "disk_drive": str(drive)}
                free_percent = 100.0 * free / total
                free_gb = round(free / _GB, 1)
        except Exception:  # pragma: no cover
            return {"disk_percent_free": None, "disk_free_gb": None, "disk_drive": str(drive)}
        return {
            "disk_percent_free": round(float(free_percent), 1) if free_percent is not None else None,
            "disk_free_gb": free_gb,
            "disk_drive": drive.drive or str(drive),
        }

    # --------------------------------------------------------------- sample
    def sample(self) -> dict[str, Any]:
        snapshot: dict[str, Any] = {
            "cpu_percent": self.cpu_percent(),
            "backend": self.backend,
        }
        snapshot.update(self.memory())
        snapshot.update(self.battery())
        snapshot.update(self.disk())
        return snapshot


def _disk_space(path: Path) -> tuple[int, int]:
    if not _IS_WINDOWS:
        usage = shutil.disk_usage(str(path))
        return usage.free, usage.total
    free_bytes = ctypes.c_ulonglong(0)
    total_bytes = ctypes.c_ulonglong(0)
    total_free = ctypes.c_ulonglong(0)
    ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        ctypes.c_wchar_p(str(path)),
        ctypes.byref(free_bytes),
        ctypes.byref(total_bytes),
        ctypes.byref(total_free),
    )
    if not ok:
        return 0, 0
    return int(total_free.value), int(total_bytes.value)


def internet_available(timeout: float = 1.5) -> bool | None:
    """TCP probe used for the connection-lost alert. None when undeterminable."""
    import socket

    for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False
