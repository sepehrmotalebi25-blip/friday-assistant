"""GPU utilisation and memory through Windows performance counters.

Windows exposes per-engine GPU counters (``GPU Engine`` and
``GPU Adapter Memory``) through PDH on Windows 10 1709 and later. They work for
Intel, AMD and NVIDIA adapters alike because the counters come from the display
driver, not from a vendor tool.

If those counters are missing (old drivers, no WDDM 2.0 adapter, remote
session) the value is reported as unavailable instead of being invented.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import POINTER, byref
from ctypes import wintypes
from typing import Any

from ..actions import ps

_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2

_ENGINE_COUNTER = r"\GPU Engine(*)\Utilization Percentage"
_MEMORY_COUNTER = r"\GPU Adapter Memory(*)\Dedicated Usage"


class _PDH_COUNTER_VALUE(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class _PDH_COUNTER_ITEM(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _PDH_COUNTER_VALUE)]


class _PdhCounters:
    """A persistent PDH query; opening it once keeps sampling cheap."""

    def __init__(self) -> None:
        self._pdh = None
        self._query = ctypes.c_void_p()
        self._engine = ctypes.c_void_p()
        self._memory = ctypes.c_void_p()
        self.error = ""
        self._open()

    def _open(self) -> None:
        if not hasattr(ctypes, "windll"):
            self.error = "Not running on Windows."
            return
        try:
            self._pdh = ctypes.WinDLL("pdh.dll")
        except OSError as exc:  # pragma: no cover
            self.error = f"pdh.dll unavailable: {exc}"
            return
        status = self._pdh.PdhOpenQueryW(None, 0, byref(self._query))
        if status != 0:
            self.error = f"PdhOpenQuery failed (0x{status & 0xFFFFFFFF:08X})"
            self._pdh = None
            return
        status = self._pdh.PdhAddEnglishCounterW(
            self._query, _ENGINE_COUNTER, 0, byref(self._engine)
        )
        if status != 0:
            self.error = f"GPU Engine counter unavailable (0x{status & 0xFFFFFFFF:08X})"
            self._pdh = None
            return
        status = self._pdh.PdhAddEnglishCounterW(
            self._query, _MEMORY_COUNTER, 0, byref(self._memory)
        )
        if status != 0:
            self._memory = ctypes.c_void_p()

    @property
    def available(self) -> bool:
        return self._pdh is not None and bool(self._engine)

    def _collect(self) -> list[tuple[str, float]]:
        if not self.available:
            return []
        if self._pdh.PdhCollectQueryData(self._query) != 0:
            return []
        return self._read_array(self._engine)

    def _read_array(self, counter: ctypes.c_void_p) -> list[tuple[str, float]]:
        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        status = self._pdh.PdhGetFormattedCounterArrayW(
            counter, _PDH_FMT_DOUBLE, byref(size), byref(count), None
        )
        if status != _PDH_MORE_DATA and size.value == 0:
            return []
        buffer = (ctypes.c_byte * max(size.value, 8))()
        status = self._pdh.PdhGetFormattedCounterArrayW(
            counter, _PDH_FMT_DOUBLE, byref(size), byref(count), buffer
        )
        if status != 0:
            return []
        items = ctypes.cast(buffer, POINTER(_PDH_COUNTER_ITEM))
        results: list[tuple[str, float]] = []
        for index in range(count.value):
            item = items[index]
            name = item.szName or ""
            if item.FmtValue.CStatus != 0:
                continue
            results.append((name, float(item.FmtValue.doubleValue)))
        return results

    def sample(self) -> dict[str, Any]:
        if not self.available:
            return {"available": False, "error": self.error, "percent": None, "memory_used_mb": None}
        engines = self._collect()
        utilisation: float | None = None
        if engines:
            total = sum(
                value for name, value in engines if "engtype_3d" in name.lower()
            )
            utilisation = max(0.0, min(100.0, total))
        memory_mb: int | None = None
        memory_rows = self._read_array(self._memory) if self._memory else []
        if memory_rows:
            memory_mb = int(round(max(value for _name, value in memory_rows) / (1024 * 1024)))
        return {
            "available": utilisation is not None,
            "percent": int(round(utilisation)) if utilisation is not None else None,
            "memory_used_mb": memory_mb,
            "error": "" if utilisation is not None else "No 3D engine counters reported.",
        }


def gpu_names() -> list[str]:
    """Adapter names from WMI (cached by the caller)."""
    result = ps.run_ps(ps.SCRIPT_GPU_NAMES, timeout=25)
    if not result.ok:
        return []
    data = result.json()
    rows = data if isinstance(data, list) else [data]
    names: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            name = str(row.get("Name") or "").strip()
            if name:
                names.append(name)
    return names


class GpuMonitor(threading.Thread):
    """Samples the GPU in a daemon thread."""

    def __init__(self, interval_seconds: float = 3.0) -> None:
        super().__init__(name="friday-gpu-monitor", daemon=True)
        self._interval = max(1.0, float(interval_seconds))
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._latest: dict[str, Any] = {
            "available": False,
            "percent": None,
            "memory_used_mb": None,
            "name": "",
            "error": "Starting up.",
        }
        self._counters: _PdhCounters | None = None
        self._names: list[str] = []
        self._started_at = 0.0

    # ------------------------------------------------------------- lifecycle
    def prime(self) -> None:
        """Initialise synchronously so the first sample is quick."""
        self._counters = _PdhCounters()
        self._names = gpu_names()
        if self._counters.available:
            # Rate counters need two collections before the first real value.
            self._counters.sample()
            time.sleep(0.6)
            self._counters.sample()
        self._started_at = time.time()

    def run(self) -> None:
        if self._counters is None:
            try:
                self.prime()
            except Exception as exc:  # pragma: no cover
                with self._lock:
                    self._latest["error"] = str(exc)
                return
        while not self._stop_event.is_set():
            self._tick()
            self._stop_event.wait(self._interval)

    def stop(self) -> None:
        self._stop_event.set()

    # ---------------------------------------------------------------- sample
    def _tick(self) -> None:
        counters = self._counters
        if counters is None:
            return
        try:
            sample = counters.sample()
        except Exception as exc:  # pragma: no cover
            sample = {"available": False, "error": str(exc), "percent": None, "memory_used_mb": None}
        sample["name"] = " + ".join(self._names)
        with self._lock:
            self._latest = sample

    def latest(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest)
