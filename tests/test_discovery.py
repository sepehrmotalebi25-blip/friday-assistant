"""Existing-resource discovery (no network, no huge files)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday import discovery
from friday.config import Settings


class DiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.assets))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def _make_model(folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model.bin").write_bytes(b"tiny")
        (folder / "config.json").write_text("{}", encoding="utf-8")
        (folder / "tokenizer.json").write_text("{}", encoding="utf-8")
        return folder

    def test_finds_model_in_asset_folder(self) -> None:
        expected = self._make_model(self.assets / "stt" / "faster-whisper-small.en")
        self.assertEqual(discovery.find_whisper_model("small.en", self.settings), expected)

    def test_incomplete_folder_is_not_a_model(self) -> None:
        folder = self.assets / "stt" / "faster-whisper-base.en"
        folder.mkdir(parents=True)
        (folder / "config.json").write_text("{}", encoding="utf-8")
        self.assertIsNone(discovery.find_whisper_model("base.en", self.settings))

    def test_finds_model_in_custom_directory(self) -> None:
        custom = self.root / "mymodels"
        expected = self._make_model(custom / "faster-whisper-tiny.en")
        self.settings.set("paths.custom_model_dirs", [str(custom)])
        self.assertEqual(discovery.find_whisper_model("tiny.en", self.settings), expected)

    def test_finds_model_in_hf_cache_snapshot(self) -> None:
        home = self.root / "hfhome"
        snapshot = (
            home
            / "hub"
            / "models--Systran--faster-whisper-tiny.en"
            / "snapshots"
            / "0123456789abcdef"
        )
        expected = self._make_model(snapshot)
        with mock.patch.dict(os.environ, {"HF_HOME": str(home)}):
            self.assertEqual(discovery.find_whisper_model("tiny.en", self.settings), expected)

    def test_dev_hints_can_be_switched_off(self) -> None:
        self.settings.set("paths.extra_search_dev_paths", False)
        self.assertEqual(discovery._dev_dirs("small.en", self.settings), [])

    def test_discover_wake_models(self) -> None:
        wake_dir = self.assets / "wakeword"
        wake_dir.mkdir(parents=True)
        (wake_dir / "friday.onnx").write_bytes(b"model")
        found = discovery.discover_wake_models(self.settings)
        self.assertIn("friday", found)

    def test_discover_piper(self) -> None:
        exe = self.assets / "engines" / "piper" / "piper.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"stub")
        # Ignore Piper installed in the developer's active venv/PATH.
        with mock.patch.object(discovery.sys, "executable", str(self.root / "python.exe")), \
                mock.patch.object(discovery.shutil, "which", return_value=None):
            self.assertEqual(discovery.find_piper_executable(self.settings), exe)

        voices = self.assets / "tts"
        voices.mkdir(parents=True)
        (voices / "en_US-lessac-medium.onnx").write_bytes(b"voice")
        (voices / "en_US-lessac-medium.onnx.json").write_text("{}", encoding="utf-8")
        found = discovery.discover_piper_voices(self.settings)
        self.assertIn("en_US-lessac-medium", found)

    def test_prefers_piper_from_active_python_environment(self) -> None:
        scripts = self.root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        expected = scripts / "piper.exe"
        expected.write_bytes(b"stub")
        with mock.patch.object(discovery.sys, "executable", str(scripts / "python.exe")):
            self.assertEqual(discovery.find_piper_executable(self.settings), expected.resolve())

    def test_summary_shape(self) -> None:
        summary = discovery.summarize(self.settings)
        for key in ("assets_dir", "whisper", "wake", "piper", "piper_voices", "hf_cache"):
            self.assertIn(key, summary)


if __name__ == "__main__":
    unittest.main()
