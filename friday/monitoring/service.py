"""Background sampling loop that feeds the HUD and the alert engine."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .alerts import AlertEngine
from .gpu import GpuMonitor
from .system import SystemMonitor, internet_available


class MonitorService(threading.Thread):
    """Samples system metrics every couple of seconds and raises alerts.

    The GPU runs on its own slower loop because its counters are more expensive
    than CPU/RAM, and connectivity is probed even less often.
    """

    def __init__(self, settings, on_snapshot: Callable[[dict[str, Any]], None] | None = None,
                 on_alert: Callable[[Any], None] | None = None) -> None:
        super().__init__(name="friday-monitor", daemon=True)
        self.settings = settings
        self.on_snapshot = on_snapshot
        self.on_alert = on_alert
        self.system = SystemMonitor()
        self.alerts = AlertEngine(settings)
        self._gpu = GpuMonitor(interval_seconds=max(1.5, settings.get_int("monitor.gpu_interval_ms", 3000) / 1000))
        self._stop_event = threading.Event()
        self._internet: bool | None = None
        self._last_internet_check = 0.0
        self._gpu_started = False
        self.last_snapshot: dict[str, Any] = {}

    # ------------------------------------------------------------------- api
    def snapshot(self) -> dict[str, Any]:
        return dict(self.last_snapshot)

    def stop(self) -> None:
        self._stop_event.set()
        self._gpu.stop()

    # ------------------------------------------------------------------ loop
    def run(self) -> None:
        try:
            self._gpu.prime()
            self._gpu.start()
            self._gpu_started = True
        except Exception:  # pragma: no cover - GPU metrics are optional
            self._gpu_started = False
        self.system.cpu_percent()  # prime the CPU delta
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception:  # pragma: no cover - a monitoring error must not kill the app
                pass
            interval = max(0.5, self.settings.get_int("monitor.interval_ms", 2000) / 1000)
            self._stop_event.wait(interval)

    def _tick(self) -> None:
        data = self.system.sample()
        gpu = self._gpu.latest() if self._gpu_started else {
            "available": False,
            "percent": None,
            "memory_used_mb": None,
            "name": "",
        }
        data.update(
            {
                "gpu_percent": gpu.get("percent") if gpu.get("available") else None,
                "gpu_memory_mb": gpu.get("memory_used_mb"),
                "gpu_name": gpu.get("name") or "",
                "gpu_available": bool(gpu.get("available")),
                "gpu_error": gpu.get("error", ""),
                "timestamp": time.time(),
            }
        )
        if self.settings.get_bool("monitor.check_internet", True):
            now = time.time()
            if now - self._last_internet_check >= 20:
                self._internet = internet_available()
                self._last_internet_check = now
            data["internet"] = self._internet
        else:
            data["internet"] = None

        self.last_snapshot = data
        if self.on_snapshot is not None:
            try:
                self.on_snapshot(data)
            except Exception:  # pragma: no cover
                pass
        for alert in self.alerts.evaluate(data):
            if self.on_alert is not None:
                try:
                    self.on_alert(alert)
                except Exception:  # pragma: no cover
                    pass
