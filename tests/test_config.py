"""Settings persistence."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.config import DEFAULTS, Settings


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_defaults_when_file_missing(self) -> None:
        settings = Settings(self.path)
        self.assertEqual(settings.get_str("ai.provider"), "local")
        self.assertEqual(settings.get_int("monitor.interval_ms"), 2000)
        self.assertFalse(settings.get_bool("wake.enabled"))
        self.assertTrue(settings.get_bool("tts.speak_on_startup"))
        self.assertFalse(self.path.exists())

    def test_set_and_round_trip(self) -> None:
        settings = Settings(self.path)
        settings.set("tts.rate", 4)
        settings.set("ai.cloud_model", "gpt-4o-mini")
        settings.set("paths.custom_model_dirs", ["C:/models"])
        self.assertTrue(settings.save())

        reloaded = Settings(self.path)
        self.assertEqual(reloaded.get_int("tts.rate"), 4)
        self.assertEqual(reloaded.get_str("ai.cloud_model"), "gpt-4o-mini")
        self.assertEqual(reloaded.get_list("paths.custom_model_dirs"), ["C:/models"])

    def test_unknown_keys_survive(self) -> None:
        self.path.write_text(
            json.dumps({"app": {"minimize_to_tray": False}, "future": {"flag": 7}}),
            encoding="utf-8",
        )
        settings = Settings(self.path)
        self.assertFalse(settings.get_bool("app.minimize_to_tray", True))
        self.assertEqual(settings.get("future.flag"), 7)
        settings.save()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["future"]["flag"], 7)
        for key in DEFAULTS:
            self.assertIn(key, data)

    def test_corrupt_file_is_backed_up(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        settings = Settings(self.path)
        self.assertEqual(settings.get_str("ai.provider"), "local")
        self.assertTrue(settings.last_error)
        self.assertTrue(self.path.with_suffix(".json.broken").exists())

    def test_type_coercion(self) -> None:
        settings = Settings(self.path)
        settings.set("monitor.battery_low", "15")
        self.assertEqual(settings.get_int("monitor.battery_low"), 15)
        settings.set("wake.enabled", "yes")
        self.assertTrue(settings.get_bool("wake.enabled"))
        self.assertEqual(settings.get_int("missing.key", 42), 42)

    def test_asset_directory_default(self) -> None:
        settings = Settings(self.path)
        self.assertEqual(settings.get_str("paths.assets_dir"), "")
        self.assertIn("Access" if False else "Assets", str(settings.assets_dir()))

        custom = Path(self.tmp.name) / "assets"
        settings.set("paths.assets_dir", str(custom))
        self.assertEqual(settings.assets_dir(), custom)


if __name__ == "__main__":
    unittest.main()
