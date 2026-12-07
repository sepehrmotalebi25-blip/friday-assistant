"""Alert thresholds, sustained conditions and cooldowns."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.config import Settings
from friday.monitoring.alerts import AlertEngine


class AlertTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "settings.json")
        self.engine = AlertEngine(self.settings)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def kinds(self, snapshot: dict, now: float) -> list[str]:
        return [alert.kind for alert in self.engine.evaluate(snapshot, now=now)]

    def test_low_battery_fires_once_per_cooldown(self) -> None:
        self.assertIn("battery_low", self.kinds({"battery_percent": 15}, 100.0))
        self.assertEqual(self.kinds({"battery_percent": 14}, 120.0), [])
        self.assertIn("battery_low", self.kinds({"battery_percent": 13}, 1200.0))

    def test_critical_battery_takes_priority(self) -> None:
        alerts = self.engine.evaluate({"battery_percent": 5}, now=100.0)
        self.assertEqual([alert.kind for alert in alerts], ["battery_critical"])
        self.assertEqual(alerts[0].severity, "critical")
        self.assertEqual(alerts[0].fields["percent"], 5)

    def test_charging_transition(self) -> None:
        self.engine.evaluate({"battery_percent": 60, "battery_charging": False}, now=100.0)
        alerts = self.engine.evaluate({"battery_percent": 61, "battery_charging": True}, now=200.0)
        self.assertIn("battery_charging", [alert.kind for alert in alerts])

    def test_sustained_cpu(self) -> None:
        self.assertNotIn("cpu_high", self.kinds({"cpu_percent": 95}, 1000.0))
        self.assertNotIn("cpu_high", self.kinds({"cpu_percent": 96}, 1030.0))
        self.assertIn("cpu_high", self.kinds({"cpu_percent": 97}, 1070.0))
        self.assertEqual(self.kinds({"cpu_percent": 20}, 1080.0), [])
        self.assertNotIn("cpu_high", self.kinds({"cpu_percent": 99}, 1090.0))
        self.assertIn("cpu_high", self.kinds({"cpu_percent": 99}, 3000.0))

    def test_high_ram(self) -> None:
        self.assertIn("ram_high", self.kinds({"ram_percent": 95}, 100.0))

    def test_low_disk_reports_the_drive(self) -> None:
        alerts = self.engine.evaluate({"disk_percent_free": 4.0, "disk_drive": "D:"}, now=100.0)
        self.assertEqual(alerts[0].kind, "disk_low")
        self.assertEqual(alerts[0].fields["drive"], "D:")

    def test_connection_transitions(self) -> None:
        self.assertIn("offline", self.kinds({"internet": False}, 100.0))
        self.assertEqual(self.kinds({"internet": False}, 200.0), [])
        self.assertIn("online", self.kinds({"internet": True}, 300.0))

    def test_temperature_is_never_invented(self) -> None:
        self.assertEqual(self.kinds({"cpu_percent": 10}, 100.0), [])
        self.assertIn("temperature_high", self.kinds({"temperature_c": 95}, 5000.0))

    def test_alerts_can_be_disabled(self) -> None:
        self.settings.set("monitor.alerts_enabled", False)
        engine = AlertEngine(self.settings)
        self.assertEqual(engine.evaluate({"battery_percent": 3}, now=100.0), [])

    def test_custom_thresholds_are_respected(self) -> None:
        self.settings.set("monitor.battery_low", 50)
        engine = AlertEngine(self.settings)
        alerts = engine.evaluate({"battery_percent": 45}, now=100.0)
        self.assertIn("battery_low", [alert.kind for alert in alerts])

    def test_snapshot_without_metrics_is_safe(self) -> None:
        self.assertEqual(self.kinds({}, 100.0), [])


if __name__ == "__main__":
    unittest.main()
