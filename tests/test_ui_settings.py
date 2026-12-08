"""Headless Qt tests for the settings dialog and the downloads page.

They are skipped automatically when PySide6 is not installed; set
QT_QPA_PLATFORM=offscreen (the module does it) and run them with the same
interpreter that runs Friday.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from PySide6.QtWidgets import QApplication
except Exception:  # pragma: no cover - optional dependency
    QApplication = None  # type: ignore

from friday.config import Settings
from friday.downloads.catalog import Component, DownloadFile
from friday.downloads.manager import DownloadManager


def _app() -> "QApplication":
    return QApplication.instance() or QApplication([])


def _pump(seconds: float = 0.2) -> None:
    app = _app()
    deadline = time.time() + seconds
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class SettingsDialogTests(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root / "Assets"
        self.assets.mkdir()
        (self.assets / "tts").mkdir()
        for stem in ("fa_IR-amir-medium", "en_US-lessac-medium"):
            (self.assets / "tts" / f"{stem}.onnx").write_bytes(b"model")
            (self.assets / "tts" / f"{stem}.onnx.json").write_text("{}", encoding="utf-8")
        # Friday discovers user wake-word models directly under Assets/wakeword.
        (self.assets / "wakeword").mkdir(parents=True)
        (self.assets / "wakeword" / "alexa_v0.1.onnx").write_bytes(b"model")
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.assets))
        self.settings.set("speech.stt_model_id", "small.en")
        self.settings.set("tts.sapi_voice", "Microsoft David Desktop")
        self.settings.set("tts.piper_voice", "fa_IR-amir-medium")
        self.settings.set("wake.model", "alexa_v0.1")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _dialog(self):
        from friday.credentials import CredentialStore
        from friday.speech.tts import SpeechEngine
        from friday.ui import settings_dialog

        dialog = settings_dialog.SettingsDialog(
            self.settings,
            CredentialStore(),
            SpeechEngine(self.settings),
            None,
            DownloadManager(self.settings),
        )
        self.addCleanup(dialog.close)
        return dialog

    def test_more_voices_button_points_at_downloads(self) -> None:
        dialog = self._dialog()
        index = dialog._tab_index["downloads"]
        self.assertEqual(index, 5)
        self.assertEqual(dialog.nav_list.item(index).text(), "DOWNLOADS")

    def test_saving_does_not_wipe_voice_or_model_choices(self) -> None:
        from friday.ui import settings_dialog

        dialog = self._dialog()
        # The SAPI list is still loading, so the combo only shows a placeholder.
        self.assertTrue(dialog.sapi_voice.currentText().startswith("("))
        with mock.patch.object(settings_dialog.autostart, "set_enabled", return_value=(True, "")), \
                mock.patch.object(settings_dialog.QMessageBox, "warning"):
            dialog._save()
        self.assertEqual(self.settings.get_str("speech.stt_model_id"), "small.en")
        self.assertEqual(self.settings.get_str("tts.sapi_voice"), "Microsoft David Desktop")
        self.assertEqual(self.settings.get_str("tts.piper_voice"), "fa_IR-amir-medium")
        self.assertEqual(self.settings.get_str("wake.model"), "alexa_v0.1")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class DownloadsViewTests(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root / "Assets"
        (self.assets / "tts").mkdir(parents=True)
        for stem in ("fa_IR-amir-medium", "en_US-lessac-medium"):
            (self.assets / "tts" / f"{stem}.onnx").write_bytes(b"model")
            (self.assets / "tts" / f"{stem}.onnx.json").write_text("{}", encoding="utf-8")
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.assets))
        self.settings.set("tts.piper_voice", "fa_IR-amir-medium")
        self.settings.set("tts.engine", "piper")
        self.components = [
            Component(
                id=f"tts.voice.{stem}",
                name=stem,
                description="unit test",
                category="tts_voice",
                files=(
                    DownloadFile(url="https://example.invalid/model", filename=f"{stem}.onnx"),
                    DownloadFile(url="https://example.invalid/config", filename=f"{stem}.onnx.json"),
                ),
                install_subdir="tts",
                marker=f"{stem}.onnx",
            )
            for stem in ("fa_IR-amir-medium", "en_US-lessac-medium")
        ]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_selected_voice_is_marked_in_use(self) -> None:
        from friday.ui.downloads_view import DownloadsView

        manager = DownloadManager(self.settings, components=self.components)
        view = DownloadsView(manager, self.settings)
        self.addCleanup(view.deleteLater)
        _pump()
        active = view._rows["tts.voice.fa_IR-amir-medium"]
        other = view._rows["tts.voice.en_US-lessac-medium"]
        self.assertEqual(active._primary.text(), "In use")
        self.assertTrue(active._select.isHidden())
        self.assertTrue(active._remove.isHidden())
        self.assertEqual(other._primary.text(), "Installed")
        self.assertFalse(other._select.isHidden())
        manager.shutdown()

    def test_removing_a_voice_keeps_the_other_one_in_the_ui(self) -> None:
        from friday.ui.downloads_view import DownloadsView

        manager = DownloadManager(self.settings, components=self.components)
        view = DownloadsView(manager, self.settings)
        self.addCleanup(view.deleteLater)
        view._handle("remove", "tts.voice.en_US-lessac-medium")
        _pump()
        self.assertTrue((self.assets / "tts" / "fa_IR-amir-medium.onnx").exists())
        self.assertFalse((self.assets / "tts" / "en_US-lessac-medium.onnx").exists())
        manager.shutdown()


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class InstallNeededTests(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root / "Assets"
        self.assets.mkdir()
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.assets))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_page_scans_itself_when_opened(self) -> None:
        from friday.ui.install_needed import InstallNeededView

        manager = DownloadManager(self.settings)
        view = InstallNeededView(manager, self.settings)
        self.addCleanup(view.deleteLater)
        self.assertFalse(view._scanned)
        view.show()
        deadline = time.time() + 10
        while time.time() < deadline and not view._scanned:
            _pump(0.05)
        self.assertTrue(view._scanned, "the page never scanned after being shown")
        self.assertTrue(view.summary.text().startswith("Scan complete"))
        manager.shutdown()


if __name__ == "__main__":
    unittest.main()
