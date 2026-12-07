"""Offline tests for speech synthesis routing and Piper playback."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.config import Settings
from friday.speech import tts


class FakePopen:
    """Minimal Piper subprocess fake that emits a valid WAV file."""

    returncode = 0
    last_instance = None

    def __init__(self, argv, **kwargs):
        self.argv = argv
        self.kwargs = kwargs
        type(self).last_instance = self
        output_flag = "-f" if "-f" in argv else "--output_file"
        output = Path(argv[argv.index(output_flag) + 1])
        with wave.open(str(output), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(22050)
            handle.writeframes(b"\x00\x00" * 2205)

    def communicate(self, input=None, timeout=None):
        self.input = input
        self.timeout = timeout
        return "", ""


class FakeWinSound:
    SND_FILENAME = 0x00020000

    def __init__(self):
        self.calls = []
        self.called = threading.Event()
        self.release = threading.Event()

    def PlaySound(self, sound, flags):
        self.calls.append((sound, flags))
        if sound is not None:
            self.called.set()
            self.release.wait(2)


class TtsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exe = self.root / "piper.exe"
        self.model = self.root / "fa_IR-amir-medium.onnx"
        self.config = self.root / "fa_IR-amir-medium.onnx.json"
        self.exe.write_bytes(b"stub")
        self.model.write_bytes(b"model")
        self.config.write_text("{}", encoding="utf-8")
        self.assets = self.root / "Assets"
        self.assets.mkdir()
        self.settings = Settings(self.root / "settings.json")
        self.settings.set("paths.assets_dir", str(self.assets))
        self.settings.set("tts.engine", "piper")
        self.settings.set("tts.piper_voice", "fa_IR-amir-medium")
        voices = self.assets / "tts"
        voices.mkdir()
        (voices / self.model.name).write_bytes(b"model")
        (voices / self.config.name).write_text("{}", encoding="utf-8")
        self.fake_sound = FakeWinSound()
        self.sound_patch = mock.patch.object(tts, "winsound", self.fake_sound)
        self.sound_patch.start()
        self.popen_patch = mock.patch.object(tts.subprocess, "Popen", FakePopen)
        self.popen_patch.start()
        self.discovery_exe_patch = mock.patch.object(
            tts.discovery, "find_piper_executable", return_value=self.exe
        )
        self.discovery_exe_patch.start()

    def tearDown(self):
        self.discovery_exe_patch.stop()
        self.popen_patch.stop()
        self.sound_patch.stop()
        self.tmp.cleanup()

    def test_piper_generates_and_plays_wav(self):
        engine = tts.PiperEngine(self.exe, self.model, self.config, self.root / "temp")
        self.assertTrue(engine.speak("سلام، فرایدی"))
        self.assertTrue(self.fake_sound.called.wait(2))
        self.assertEqual(self.fake_sound.calls[-1][1], self.fake_sound.SND_FILENAME)
        self.assertEqual(FakePopen.last_instance.kwargs["cwd"], str(self.exe.parent))
        self.assertEqual(FakePopen.last_instance.kwargs["encoding"], "utf-8")
        self.assertEqual(FakePopen.last_instance.kwargs["env"]["PYTHONUTF8"], "1")
        self.assertEqual(FakePopen.last_instance.kwargs["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertIn("سلام، فرایدی", FakePopen.last_instance.input)
        self.assertTrue(engine.speaking)
        self.fake_sound.release.set()
        deadline = time.time() + 2
        while engine.speaking and time.time() < deadline:
            time.sleep(0.01)
        self.assertFalse(engine.speaking)

    def test_uses_the_installed_python_piper_module_when_it_matches_the_active_venv(self):
        scripts = self.root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        exe = scripts / "piper.exe"
        exe.write_bytes(b"stub")
        with mock.patch.object(tts.sys, "executable", str(scripts / "python.exe")), mock.patch.object(
            tts.importlib.util, "find_spec", return_value=object()
        ):
            engine = tts.PiperEngine(exe, self.model, self.config, self.root / "module-temp")
            self.assertTrue(engine._python_module)
            self.assertTrue(engine.speak("سلام"))
            self.assertEqual(
                FakePopen.last_instance.argv[:3],
                [str(scripts / "python.exe"), "-m", "piper"],
            )
            self.fake_sound.release.set()

    def test_pythonw_launch_uses_console_python_for_piper_pipes(self):
        scripts = self.root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        piper_cli = scripts / "piper.exe"
        piper_cli.write_bytes(b"stub")
        pythonw = scripts / "pythonw.exe"
        pythonw.write_bytes(b"stub")
        python = scripts / "python.exe"
        python.write_bytes(b"stub")
        with mock.patch.object(tts.sys, "executable", str(pythonw)), mock.patch.object(
            tts.importlib.util, "find_spec", return_value=object()
        ):
            engine = tts.PiperEngine(piper_cli, self.model, self.config, self.root / "pythonw-temp")
            self.assertTrue(engine._python_module)
            self.assertEqual(engine._active_python_executable(), python.resolve())
            self.assertTrue(engine.speak("سلام"))
            self.assertEqual(FakePopen.last_instance.argv[0], str(python))
            self.fake_sound.release.set()

    def test_invalid_missing_config_is_reported(self):
        engine = tts.PiperEngine(self.exe, self.model, self.root / "missing.json", self.root / "temp")
        self.assertFalse(engine.speak("سلام"))
        self.assertIn("configuration not found", engine.last_error)

    def test_persian_piper_routes_english_text_to_windows_sapi(self):
        speech = tts.SpeechEngine(self.settings)
        fake_engine = SimpleNamespace(speak=mock.Mock(return_value=True), last_error="", speaking=False)
        speech._piper = mock.Mock(return_value=fake_engine)
        speech._sapi_speak = mock.Mock(return_value=True)

        self.assertTrue(speech.speak("Hello sir. How can I help you today?"))

        speech._sapi_speak.assert_called_once_with("Hello sir. How can I help you today?")
        fake_engine.speak.assert_not_called()

    def test_persian_piper_routes_persian_text_to_amir(self):
        speech = tts.SpeechEngine(self.settings)
        fake_engine = SimpleNamespace(speak=mock.Mock(return_value=True), last_error="", speaking=False)
        speech._piper = mock.Mock(return_value=fake_engine)
        speech._sapi_speak = mock.Mock(return_value=True)

        self.assertTrue(speech.speak("سلام، چطور می‌تونم کمکت کنم؟"))

        fake_engine.speak.assert_called_once_with("سلام، چطور می‌تونم کمکت کنم؟")
        speech._sapi_speak.assert_not_called()

    def test_piper_only_setting_keeps_using_piper_for_english(self):
        speech = tts.SpeechEngine(self.settings)
        self.settings.set("tts.engine", "piper_only")
        fake_engine = SimpleNamespace(speak=mock.Mock(return_value=True), last_error="", speaking=False)
        speech._piper = mock.Mock(return_value=fake_engine)
        speech._sapi_speak = mock.Mock(return_value=True)

        self.assertTrue(speech.speak("Hello sir."))

        fake_engine.speak.assert_called_once_with("Hello sir.")
        speech._sapi_speak.assert_not_called()

    def test_selected_piper_failure_does_not_silently_use_sapi(self):
        speech = tts.SpeechEngine(self.settings)
        fake_engine = SimpleNamespace(speak=lambda _text: False, last_error="synthetic failure", speaking=False)
        speech._piper = lambda: fake_engine
        speech._sapi_speak = mock.Mock(return_value=True)
        self.assertFalse(speech.speak("سلام"))
        self.assertEqual(speech.last_error, "synthetic failure")
        speech._sapi_speak.assert_not_called()

    def test_persian_voice_test_uses_persian_sample_without_mutating_settings(self):
        speech = tts.SpeechEngine(self.settings)
        seen = []
        fake_engine = SimpleNamespace(speak=lambda text: seen.append(text) or True, last_error="", speaking=False)
        speech._piper = lambda **_kwargs: fake_engine
        self.settings.set("tts.engine", "sapi")
        self.settings.set("tts.piper_voice", "en_US-lessac-medium")
        self.assertTrue(speech.test_voice("piper:fa_IR-amir-medium"))
        self.assertIn("سلام", seen[0])
        self.assertEqual(self.settings.get_str("tts.engine"), "sapi")
        self.assertEqual(self.settings.get_str("tts.piper_voice"), "en_US-lessac-medium")


if __name__ == "__main__":
    unittest.main()
