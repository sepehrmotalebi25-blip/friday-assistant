"""Regression tests for the 1.0.2 fixes (speech flow, command parsing, apps, downloads)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday import discovery, intents
from friday.actions import apps
from friday.config import Settings
from friday.downloads.catalog import COMPONENTS, by_id
from friday.downloads.manager import DownloadManager
from friday.speech import stt
from friday.speech.tts import SapiWorker


def action(text: str):
    intent = intents.parse(text)
    return (intent.action.name, dict(intent.action.params)) if intent.is_action else (intent.kind, intent.key)


class SpokenCommandTests(unittest.TestCase):
    """Whisper adds punctuation and filler; typed-command patterns used to miss it."""

    def test_trailing_punctuation_and_filler(self) -> None:
        self.assertEqual(action("Open Chrome."), ("app.launch", {"app": "chrome"}))
        self.assertEqual(action("کروم رو باز کن."), ("app.launch", {"app": "کروم"}))
        self.assertEqual(action("تلگرام را ببند."), ("app.close", {"app": "تلگرام", "force": False}))
        self.assertEqual(action("Friday, open notepad please."), ("app.launch", {"app": "notepad"}))
        self.assertEqual(action("لطفا کروم رو باز کن"), ("app.launch", {"app": "کروم"}))
        self.assertEqual(action("وای فای رو خاموش کن."), ("wifi.set", {"enabled": False}))

    def test_telegram_is_not_a_system_report(self) -> None:
        # "ram" used to match inside "Telegram" and "program".
        self.assertEqual(action("open Telegram"), ("app.launch", {"app": "telegram"}))
        self.assertEqual(action("open Instagram"), ("app.launch", {"app": "instagram"}))
        self.assertEqual(action("how much RAM am I using")[0], "system.report")
        self.assertEqual(action("رم چقدر مصرف شده")[0], "system.report")

    def test_relative_amounts(self) -> None:
        self.assertEqual(action("turn the volume up by 20"), ("volume.adjust", {"delta": 20}))
        self.assertEqual(action("set the volume to 30"), ("volume.set", {"percent": 30}))
        self.assertEqual(action("increase the brightness by 20"), ("brightness.adjust", {"delta": 20}))
        self.assertEqual(action("صدا رو ۵۰ کن"), ("volume.set", {"percent": 50}))
        self.assertEqual(action("صدا رو ۲۰ درصد زیاد کن"), ("volume.adjust", {"delta": 20}))
        self.assertEqual(action("turn the sound off"), ("volume.mute", {"muted": True}))

    def test_long_questions_are_not_smalltalk(self) -> None:
        self.assertEqual(intents.parse("Can you help me write an email to my boss about the delay?").kind, "chat")
        self.assertEqual(intents.parse("تو می تونی به من در نوشتن یه ایمیل کمک کنی؟").kind, "chat")

    def test_confirmation_words(self) -> None:
        for word in ("Yes.", "بله،", "Yes, please.", "do it"):
            self.assertTrue(intents.is_yes(word), word)
        for word in ("No.", "نه.", "don't", "Nope!"):
            self.assertTrue(intents.is_no(word), word)
        self.assertFalse(intents.is_yes("no thanks"))

    def test_status_question(self) -> None:
        self.assertEqual(action("is Bluetooth on?")[0], "bluetooth.status")
        self.assertEqual(action("کروم بازه؟"), ("app.status", {"app": "کروم"}))


class AppResolutionTests(unittest.TestCase):
    def test_unknown_name_does_not_open_powershell(self) -> None:
        with mock.patch.object(apps, "start_menu_shortcuts", return_value={}):
            self.assertEqual(apps.resolve("photoshop"), (None, None))
            self.assertEqual(apps.resolve("ps"), (None, None))

    def test_known_names_and_typos(self) -> None:
        with mock.patch.object(apps, "start_menu_shortcuts", return_value={}):
            for spoken, key in (
                ("Google Chrome", "chrome"), ("کروم", "chrome"), ("notpad", "notepad"),
                ("spotifi", "spotify"), ("ماشین حساب", "calculator"), ("تنظیمات", "settings"),
                ("vs code", "code"),
            ):
                entry, _ = apps.resolve(spoken)
                self.assertIsNotNone(entry, spoken)
                self.assertEqual(entry.key, key, spoken)


class RecorderTests(unittest.TestCase):
    def test_silence_does_not_count_before_speech(self) -> None:
        if stt.np is None:
            self.skipTest("numpy not installed")
        recorder = stt.Recorder(silence_threshold=0.012)
        recorder._stream = object()  # pretend to be recording
        recorder._started_at = recorder._last_loud = stt.time.monotonic() - 5
        self.assertEqual(recorder.silent_seconds(), 0.0)  # nobody has spoken yet
        quiet = stt.np.zeros((320, 1), dtype="float32")
        for _ in range(25):
            recorder._callback(quiet, 320, None, None)
        self.assertFalse(recorder.heard_speech)
        loud = (stt.np.ones((320, 1), dtype="float32") * 0.2)
        recorder._callback(loud, 320, None, None)
        self.assertTrue(recorder.heard_speech)

    def test_quiet_microphone_is_still_detected(self) -> None:
        if stt.np is None:
            self.skipTest("numpy not installed")
        recorder = stt.Recorder(silence_threshold=0.012)
        recorder._stream = object()
        recorder._started_at = recorder._last_loud = stt.time.monotonic()
        floor = stt.np.ones((320, 1), dtype="float32") * 0.0005
        for _ in range(25):
            recorder._callback(floor, 320, None, None)
        soft_speech = stt.np.ones((320, 1), dtype="float32") * 0.006  # below the old 0.012 cut-off
        recorder._callback(soft_speech, 320, None, None)
        self.assertTrue(recorder.heard_speech)


class ModelChoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = Settings(root / "settings.json")
        self.settings.set("paths.assets_dir", str(root / "assets"))
        self.settings.set("paths.extra_search_dev_paths", False)
        self.root = root

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _model(self, model_id: str) -> None:
        folder = self.root / "assets" / "stt" / f"faster-whisper-{model_id}"
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(b"x")
        (folder / "config.json").write_text("{}", encoding="utf-8")

    def test_persian_setting_never_selects_a_multilingual_microphone_model(self) -> None:
        self._model("small.en")
        self._model("small")
        with mock.patch.object(discovery, "hf_snapshot", return_value=None):
            model_id, path, note = discovery.pick_whisper_model(self.settings, "fa")
        self.assertEqual(model_id, "small.en")
        self.assertTrue(path.name.endswith("small.en"))
        self.assertEqual(note, "")

    def test_english_only_model_is_kept_for_english(self) -> None:
        self._model("small.en")
        self._model("small")
        with mock.patch.object(discovery, "hf_snapshot", return_value=None):
            model_id, _path, note = discovery.pick_whisper_model(self.settings, "en")
        self.assertEqual(model_id, "small.en")
        self.assertEqual(note, "")

    def test_discovery_lists_only_english_only_models(self) -> None:
        self._model("small.en")
        self._model("small")
        found = discovery.discover_whisper_models(self.settings)
        self.assertIn("small.en", found)
        self.assertIn("small", found)

    def test_custom_english_model_folder_keeps_its_model_id(self) -> None:
        self._model("small.en")
        folder = self.root / "assets" / "stt" / "faster-whisper-small.en"
        self.settings.set("speech.stt_model_path", str(folder))
        with mock.patch.object(discovery, "hf_snapshot", return_value=None):
            model_id, path, note = discovery.pick_whisper_model(self.settings, "en")
        self.assertEqual(model_id, "small.en")
        self.assertEqual(path, folder)
        self.assertEqual(note, "")

    def test_multilingual_checkpoint_is_available_for_auto_detection(self) -> None:
        self._model("small")
        self.settings.set("speech.stt_model_id", "small")
        with mock.patch.object(discovery, "hf_snapshot", return_value=None):
            model_id, path, note = discovery.pick_whisper_model(self.settings, "auto")
        self.assertEqual(model_id, "small")
        self.assertEqual(path.name, "faster-whisper-small")
        self.assertEqual(note, "")


class SapiWorkerProtocolTests(unittest.TestCase):
    def test_worker_script_does_not_rely_on_script_block_events(self) -> None:
        script = (ROOT / "friday" / "speech" / "tts_worker.ps1").read_text(encoding="utf-8")
        self.assertNotIn("add_SpeakCompleted", script)  # cannot fire while blocked in ReadLine
        self.assertIn("FridayStdin", script)
        self.assertIn("UTF8Encoding($false)", script)  # no byte-order mark on READY


class DownloadFixesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.root / "assets"))
        self.settings.set("paths.extra_search_dev_paths", False)
        self.manager = DownloadManager(self.settings)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_piper_zip_layout_counts_as_installed(self) -> None:
        component = by_id("tts.engine.piper")
        exe = self.root / "assets" / "engines" / "piper" / "piper" / "piper.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"x")
        self.manager.invalidate()
        self.assertTrue(self.manager.is_installed(component))

    def test_removing_one_voice_keeps_the_others(self) -> None:
        tts = self.root / "assets" / "tts"
        tts.mkdir(parents=True)
        for name in ("fa_IR-amir-medium.onnx", "fa_IR-amir-medium.onnx.json",
                     "en_US-lessac-medium.onnx", "en_US-lessac-medium.onnx.json"):
            (tts / name).write_bytes(b"x")
        ok, _message = self.manager.remove("tts.voice.fa_IR-amir-medium")
        self.assertTrue(ok)
        self.assertFalse((tts / "fa_IR-amir-medium.onnx").exists())
        self.assertTrue((tts / "en_US-lessac-medium.onnx").exists())
        self.assertTrue((tts / "en_US-lessac-medium.onnx.json").exists())

    def test_python_packages_are_installable_components(self) -> None:
        ids = {c.id for c in COMPONENTS if c.kind == "pip"}
        self.assertTrue({"py.faster-whisper", "py.sounddevice", "py.numpy"} <= ids)
        snapshot = {item["id"]: item for item in self.manager.snapshot()}
        self.assertIn("installed", snapshot["py.numpy"])

    def test_pip_requirement_is_validated(self) -> None:
        from friday.downloads.catalog import Component

        bad = Component(id="py.evil", name="x", description="", category="python", kind="pip",
                        extra={"requirement": "numpy; rm -rf /", "module": "friday_no_such_module_xyz"})
        manager = DownloadManager(self.settings, components=[bad])
        ok, _ = manager.start("py.evil")
        self.assertTrue(ok)
        import time
        for _ in range(50):
            task = manager.task("py.evil")
            if task and task.state == "error":
                break
            time.sleep(0.1)
        self.assertEqual(manager.task("py.evil").state, "error")
        self.assertIn("Invalid package requirement", manager.task("py.evil").error)
        manager.shutdown()

    def test_whisper_files_include_preprocessor_config(self) -> None:
        names = {f.filename for f in by_id("stt.small.en").files}
        self.assertIn("preprocessor_config.json", names)


if __name__ == "__main__":
    unittest.main()
