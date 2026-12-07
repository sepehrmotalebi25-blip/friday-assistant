"""System and GPU sampling through the Win32 fallbacks."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.monitoring.gpu import GpuMonitor
from friday.monitoring.system import SystemMonitor


class SystemMonitorTests(unittest.TestCase):
    def test_sample_shape(self) -> None:
        monitor = SystemMonitor()
        monitor.cpu_percent()  # prime the delta
        snapshot = monitor.sample()
        for key in (
            "cpu_percent",
            "ram_percent",
            "ram_total_gb",
            "ram_used_gb",
            "battery_percent",
            "battery_charging",
            "disk_percent_free",
            "disk_free_gb",
            "disk_drive",
        ):
            self.assertIn(key, snapshot)

    def test_values_are_sane(self) -> None:
        monitor = SystemMonitor()
        monitor.cpu_percent()
        snapshot = monitor.sample()
        for key in ("cpu_percent", "ram_percent", "disk_percent_free"):
            value = snapshot[key]
            if value is not None:
                self.assertGreaterEqual(value, 0.0, key)
                self.assertLessEqual(value, 100.0, key)
        if snapshot["battery_percent"] is not None:
            self.assertGreaterEqual(snapshot["battery_percent"], 0)
            self.assertLessEqual(snapshot["battery_percent"], 100)

    def test_memory_totals_are_positive(self) -> None:
        monitor = SystemMonitor()
        memory = monitor.memory()
        if memory["ram_total_gb"] is not None:
            self.assertGreater(memory["ram_total_gb"], 0.0)

    def test_battery_never_exceeds_100(self) -> None:
        battery = SystemMonitor().battery()
        percent = battery["battery_percent"]
        self.assertTrue(percent is None or 0 <= percent <= 100)


class GpuMonitorTests(unittest.TestCase):
    def test_latest_is_a_dict_before_start(self) -> None:
        monitor = GpuMonitor(interval_seconds=2.0)
        latest = monitor.latest()
        self.assertIn("available", latest)
        self.assertIn("percent", latest)
        monitor.stop()


if __name__ == "__main__":
    unittest.main()
