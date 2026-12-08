"""Headless assistant behaviour with a fake microphone, voice and model."""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday import personality
from friday.assistant import Assistant
from friday.config import Settings
from friday.monitoring.alerts import Alert
from friday.personality import Voice


class FakeSpeech:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.speaking = False
        self.stopped = 0
        self.last_error = ""

    def speak(self, text: str) -> bool:
        self.spoken.append(text)
        return True

    def stop(self) -> None:
        self.stopped += 1

    def shutdown(self) -> None:
        pass


class FakeWake:
    def __init__(self) -> None:
        self.paused = False
        self.pause_calls = 0
        self.resume_calls = 0
        self.stopped = False

    def is_alive(self) -> bool:
        return not self.stopped

    def pause_and_wait(self, timeout: float = 3.0) -> bool:
        self.pause_calls += 1
        self.paused = True
        return True

    def resume(self) -> None:
        self.resume_calls += 1
        self.paused = False

    def stop(self) -> None:
        self.stopped = True


class FakeRouter:
    def __init__(self, reply: str = "Here is the answer.", error: Exception | None = None) -> None:
        self.reply_text = reply
        self.error = error
        self.calls: list[list[dict]] = []
        self._provider = "local"

    def provider(self) -> str:
        return self._provider

    def reply(self, history, language: str = "en") -> str:
        self.calls.append(list(history))
        if self.error is not None:
            raise self.error
        return self.reply_text


class AssistantTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "settings.json")
        # Keep tests isolated from real user-installed models under LocalAppData.
        self.assets = Path(self.tmp.name) / "Assets"
        self.assets.mkdir()
        self.settings.set("paths.assets_dir", str(self.assets))
        self.settings.set("tts.speak_replies", True)
        self.speech = FakeSpeech()
        self.router = FakeRouter()
        self.messages: list[tuple[str, str]] = []
        self.alerts: list[tuple[str, str]] = []
        self.states: list[str] = []
        self.assistant = Assistant(
            self.settings,
            Voice(profile_path=personality.BUNDLED_PROFILE),
            self.speech,
            self.router,
            snapshot_provider=lambda: {
                "cpu_percent": 21.0,
                "ram_percent": 55.0,
                "gpu_percent": 3,
                "gpu_name": "Test GPU",
            },
        )
        self.assistant.on_message = lambda role, text: self.messages.append((role, text))
        self.assistant.on_alert = lambda severity, text: self.alerts.append((severity, text))
        self.assistant.on_state = self.states.append

    def tearDown(self) -> None:
        self.assistant.shutdown()
        self.tmp.cleanup()

    # ------------------------------------------------------------- utilities
    def wait_for(self, predicate, timeout: float = 8.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def friday_lines(self) -> list[str]:
        return [text for role, text in self.messages if role == "friday"]

    # ----------------------------------------------------------------- tests
    def test_chat_goes_through_the_router(self) -> None:
        self.assistant.submit("explain what a checksum is")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertEqual(self.friday_lines()[0], "Here is the answer.")
        self.assertEqual(len(self.router.calls), 1)
        self.assertTrue(self.speech.spoken)
        self.assertIn("thinking", self.states)

    def test_smalltalk_does_not_call_the_model(self) -> None:
        self.assistant.submit("hello")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertEqual(self.router.calls, [])
        self.assertTrue(self.friday_lines()[0])

    def test_action_report_uses_live_metrics(self) -> None:
        self.assistant.submit("system status")
        self.assertTrue(
            self.wait_for(lambda: any("21 percent" in text for text in self.friday_lines()))
        )
        self.assertTrue(self.router.calls == [])

    def test_unknown_application_is_reported_honestly(self) -> None:
        self.assistant.submit("open zzqqxnotanapp")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertTrue(any("zzqqxnotanapp" in text for text in self.friday_lines()))

    def test_closing_an_app_asks_first_and_can_be_cancelled(self) -> None:
        self.assistant.submit("close notepad")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertIsNotNone(self.assistant._pending)
        self.assistant.submit("no")
        self.assertTrue(self.wait_for(lambda: self.assistant._pending is None))
        self.assertTrue(self.wait_for(lambda: len(self.friday_lines()) >= 2))

    def test_cloud_without_consent_never_transmits(self) -> None:
        self.router._provider = "cloud"
        self.assistant.submit("write me a poem")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertEqual(self.router.calls, [])
        self.assertIn("Cloud answers are off", self.friday_lines()[0])

    def test_provider_error_is_explained(self) -> None:
        self.router.error = RuntimeError("connection refused")
        self.assistant.submit("tell me something")
        self.assertTrue(self.wait_for(lambda: self.friday_lines()))
        self.assertIn("connection refused", self.friday_lines()[0])

    def test_alert_is_spoken_and_forwarded(self) -> None:
        self.assistant.report_alert(
            Alert(kind="battery_low", speech_key="alert_low_battery", severity="warning", fields={"percent": 15})
        )
        self.assertTrue(self.wait_for(lambda: self.alerts))
        severity, text = self.alerts[0]
        self.assertEqual(severity, "warning")
        self.assertIn("15", text)
        self.assertTrue(any("15" in line for line in self.speech.spoken))

    def test_history_is_bounded(self) -> None:
        for index in range(30):
            self.assistant.submit(f"message {index}")
        self.assertTrue(self.wait_for(lambda: len(self.router.calls) >= 30, timeout=20))
        self.assertLessEqual(len(self.assistant.history), 24)

    def test_stop_speaking_resets_state(self) -> None:
        self.assistant.stop_speaking()
        self.assertEqual(self.speech.stopped, 1)





    def test_microphone_rejects_persian_transcript_even_if_model_returns_it(self) -> None:
        from types import SimpleNamespace

        class PersianTranscript:
            def transcribe(self, _samples):
                return SimpleNamespace(text="سلام")

        self.assistant._ensure_transcriber = lambda: PersianTranscript()
        samples = [0.01] * int(0.5 * 16000)
        self.assistant._transcribe_and_process(samples, heard=True, peak=0.1)
        self.assertFalse(any(role == "you" for role, _text in self.messages))
        self.assertTrue(any("spoken English" in line for line in self.speech.spoken))

    def test_multilingual_whisper_checkpoint_uses_auto_language_detection(self) -> None:
        model_dir = Path(self.tmp.name) / "faster-whisper-base"
        model_dir.mkdir()
        with mock.patch(
            "friday.assistant.discovery.pick_whisper_model",
            return_value=("base", model_dir, ""),
        ):
            transcriber = self.assistant._ensure_transcriber()
        self.assertIsNotNone(transcriber)
        self.assertEqual(transcriber.language, "auto")


    def test_start_listening_pauses_wake_before_opening_recorder(self) -> None:
        detector = FakeWake()
        self.assistant._wake = detector
        events = []

        def recorder_start() -> None:
            events.append(("recorder-start", detector.paused))

        with mock.patch.object(self.assistant.recorder, "start", side_effect=recorder_start):
            self.assertTrue(self.assistant.start_listening(hold=True))
        self.assertEqual(events, [("recorder-start", True)])
        self.assistant.cancel_listening()
        self.assertTrue(self.wait_for(lambda: detector.resume_calls == 1))

    def test_wake_listener_releases_mic_before_manual_interaction(self) -> None:
        detector = FakeWake()
        self.assistant._wake = detector
        self.assertTrue(self.assistant._pause_wake_for_interaction())
        self.assertTrue(detector.paused)
        self.assertEqual(detector.pause_calls, 1)

    def test_wake_listener_resumes_after_interaction_is_idle(self) -> None:
        detector = FakeWake()
        self.assistant._wake = detector
        self.assertTrue(self.assistant._pause_wake_for_interaction())
        # The recorder's stop flag stays set after a command; it must not block wake resume.
        self.assistant._monitor_stop.set()
        self.assistant._schedule_wake_resume()
        self.assertTrue(self.wait_for(lambda: detector.resume_calls == 1))
        self.assertFalse(detector.paused)

    def test_typed_persian_reply_language_is_independent_of_english_microphone(self) -> None:
        self.settings.set("assistant.reply_language", "auto")
        self.settings.set("speech.language", "fa")  # stale legacy value must not affect STT
        self.assertEqual(self.assistant.preferred_language(), "auto")
        self.assertEqual(self.assistant._resolve_language("سلام، خوبی؟"), "fa")
        self.assertEqual(self.assistant._resolve_language("Hello, how are you?"), "en")

    def test_startup_greeting_is_spoken_and_added_to_chat(self) -> None:
        message = self.assistant.startup_greeting("en")
        self.assertTrue(message)
        self.assertIn(message, self.speech.spoken)
        self.assertIn(("friday", message), self.messages)

    def test_tts_failure_is_reported_and_state_returns_to_idle(self) -> None:
        self.speech.last_error = "Speech worker unavailable"
        self.speech.speak = lambda _text: False
        self.assistant.say("Hello", speak=True)
        self.assertEqual(self.assistant.state, "idle")
        self.assertIn(
            ("system", "Voice output is unavailable: Speech worker unavailable"),
            self.messages,
        )

    def test_wake_word_reports_missing_model(self) -> None:
        # Do not let real models in the developer's global Assets folder
        # influence this test. The test specifically covers an empty model list.
        with mock.patch(
            "friday.speech.wake.discovery.discover_wake_models",
            return_value={},
        ):
            ok, message = self.assistant.enable_wake_word()
        self.assertFalse(ok)
        self.assertIn("wake", message.lower())


if __name__ == "__main__":
    unittest.main()
