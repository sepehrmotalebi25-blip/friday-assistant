"""Regression tests for microphone capture, English-only STT and wake-word lifecycle."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from friday.speech import stt, wake


class SpeechRecognitionTests(unittest.TestCase):
    def test_english_only_model_is_identified(self):
        self.assertTrue(stt.is_english_only_model(r"C:\models\faster-whisper-small.en"))
        self.assertFalse(stt.is_english_only_model(r"C:\models\faster-whisper-base"))

    def test_auto_or_persian_refuses_english_only_checkpoint_before_loading(self):
        for language in ("auto", "fa"):
            transcriber = stt.Transcriber(Path("faster-whisper-small.en"), language=language)
            with self.assertRaisesRegex(stt.SttError, "English-only"):
                transcriber.transcribe(np.ones(16000, dtype="float32"))
            self.assertFalse(transcriber.loaded)

    def test_recorder_ignores_steady_background_noise_and_detects_speech(self):
        recorder = stt.Recorder(silence_threshold=0.012)
        noise = np.full((320,), 0.001, dtype="float32")
        speech = np.full((320,), 0.025, dtype="float32")
        for _ in range(20):
            recorder._callback(noise, len(noise), None, None)
        self.assertFalse(recorder.speech_detected)
        for _ in range(3):
            recorder._callback(speech, len(speech), None, None)
        self.assertTrue(recorder.speech_detected)
        self.assertGreater(recorder.level, 0.0)

    def test_recorder_uses_hysteresis_for_trailing_silence(self):
        recorder = stt.Recorder(silence_threshold=0.012)
        speech = np.full((320,), 0.025, dtype="float32")
        quiet = np.full((320,), 0.0, dtype="float32")
        for _ in range(3):
            recorder._callback(speech, len(speech), None, None)
        self.assertTrue(recorder.speech_detected)
        last_loud = recorder._last_loud
        recorder._callback(quiet, len(quiet), None, None)
        self.assertEqual(recorder._last_loud, last_loud)

    def test_first_word_is_not_learned_as_background_during_calibration(self):
        recorder = stt.Recorder(silence_threshold=0.012)
        recorder._calibration_until = time.monotonic() + 2.0
        speech = np.full((320,), 0.025, dtype="float32")
        initial_noise_floor = recorder._noise_floor
        for _ in range(3):
            recorder._callback(speech, len(speech), None, None)
        self.assertTrue(recorder.speech_detected)
        self.assertEqual(recorder._noise_floor, initial_noise_floor)


    def test_stop_keeps_audio_from_the_final_portaudio_callback(self):
        recorder = stt.Recorder()
        first = np.full((4,), 0.01, dtype="float32")
        final = np.full((4,), 0.02, dtype="float32")
        recorder._chunks = [first]

        class FinalCallbackStream:
            def stop(self):
                recorder._callback(final, len(final), None, None)

            def close(self):
                pass

        recorder._stream = FinalCallbackStream()
        samples = recorder.stop()
        self.assertEqual(samples.size, 8)
        np.testing.assert_array_equal(samples[-4:], final)

    def test_new_recording_waits_until_previous_stream_is_closed(self):
        entered_stop = threading.Event()
        allow_stop = threading.Event()
        finished_start = threading.Event()
        opened = []
        recorder = stt.Recorder()

        class OldStream:
            def stop(self):
                entered_stop.set()
                allow_stop.wait(2.0)

            def close(self):
                pass

        class NewStream:
            def start(self):
                opened.append(True)

            def stop(self):
                pass

            def close(self):
                pass

        class FakeSoundDevice:
            @staticmethod
            def InputStream(**_kwargs):
                return NewStream()

        recorder._stream = OldStream()
        stop_thread = threading.Thread(target=recorder.stop)
        with mock.patch.object(stt, "sd", FakeSoundDevice()):
            recorder._candidate_rates = lambda: [16000]
            stop_thread.start()
            self.assertTrue(entered_stop.wait(1.0))
            start_thread = threading.Thread(target=lambda: (recorder.start(), finished_start.set()))
            start_thread.start()
            time.sleep(0.05)
            self.assertFalse(finished_start.is_set(), "a new stream must wait for the old stream to close")
            allow_stop.set()
            stop_thread.join(2.0)
            start_thread.join(2.0)
            self.assertTrue(finished_start.is_set())
            self.assertTrue(recorder.is_recording)
            recorder.cancel()
        self.assertEqual(opened, [True])

    def test_failed_microphone_start_closes_the_partial_stream(self):
        class FailedStream:
            closed = False

            def start(self):
                raise RuntimeError("device refused stream")

            def stop(self):
                pass

            def close(self):
                self.closed = True

        stream = FailedStream()

        class FakeSoundDevice:
            @staticmethod
            def InputStream(**_kwargs):
                return stream

        recorder = stt.Recorder()
        recorder._candidate_rates = lambda: [16000]
        with mock.patch.object(stt, "sd", FakeSoundDevice()):
            with self.assertRaises(stt.MicrophoneError):
                recorder.start()
        self.assertTrue(stream.closed)

class WakeModelLoadingTests(unittest.TestCase):
    def test_tflite_file_selects_tflite_runtime(self):
        calls = []

        class FakeModel:
            def __init__(self, **kwargs):
                calls.append(kwargs)

        import types
        fake_package = types.ModuleType("openwakeword")
        fake_package.__path__ = []
        fake_model_module = types.ModuleType("openwakeword.model")
        fake_model_module.Model = FakeModel
        with mock.patch.object(wake, "engine_available", return_value=(True, "")), mock.patch.dict(
            sys.modules,
            {"openwakeword": fake_package, "openwakeword.model": fake_model_module},
        ):
            with tempfile.TemporaryDirectory() as folder:
                model_path = Path(folder) / "custom.tflite"
                model_path.write_bytes(b"stub")
                detector = wake.WakeWordDetector(model_path, lambda: None)
                detector._load_model()
        self.assertEqual(calls[0]["inference_framework"], "tflite")


class _FakeStream:
    def __init__(self):
        self.closed = False
        self.started = False

    def start(self):
        self.started = True

    def read(self, frames):
        time.sleep(0.005)
        return np.zeros((frames, 1), dtype="int16"), False

    def stop(self):
        pass

    def close(self):
        self.closed = True


class _FakeWakeModel:
    def __init__(self, scores):
        self.scores = list(scores)
        self.resets = 0

    def predict(self, _audio):
        if self.scores:
            return {"custom": self.scores.pop(0)}
        return {"custom": 0.0}

    def reset(self):
        self.resets += 1


class WakeLifecycleTests(unittest.TestCase):
    def test_pause_resume_releases_and_reopens_microphone(self):
        streams = []

        class FakeSoundDevice:
            @staticmethod
            def query_devices(device, kind):
                return {"default_samplerate": 16000}

            @staticmethod
            def InputStream(**_kwargs):
                stream = _FakeStream()
                streams.append(stream)
                return stream

        fake_model = _FakeWakeModel([])
        detector = wake.WakeWordDetector(Path("fake.onnx"), lambda: None)
        detector._load_model = lambda: setattr(detector, "_model", fake_model)
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSoundDevice()}):
            detector.start()
            self.assertTrue(detector.wait_until_ready(2.0))
            self.assertTrue(detector.pause_and_wait(timeout=2.0))
            self.assertTrue(streams[0].closed, "pause_and_wait must acknowledge actual stream closure")
            detector.resume()
            deadline = time.time() + 2.0
            while len(streams) < 2:
                if time.time() >= deadline:
                    self.fail("wake detector did not reopen the input stream on resume")
                time.sleep(0.01)
            detector.stop()
            detector.join(timeout=2.0)
        self.assertFalse(detector.is_alive())

    def test_wake_listener_retries_transient_microphone_open_failures(self):
        calls = []

        class FakeSoundDevice:
            @staticmethod
            def query_devices(device, kind):
                return {"default_samplerate": 16000}

            @staticmethod
            def InputStream(**_kwargs):
                calls.append(True)
                if len(calls) <= 3:
                    raise RuntimeError("device is temporarily busy")
                return _FakeStream()

        detector = wake.WakeWordDetector(Path("fake.onnx"), lambda: None)
        detector._load_model = lambda: setattr(detector, "_model", _FakeWakeModel([]))
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSoundDevice()}):
            detector.start()
            self.assertTrue(detector.wait_until_ready(3.0))
            self.assertFalse(detector.last_error)
            detector.stop()
            detector.join(timeout=2.0)
        self.assertFalse(detector.is_alive())
        self.assertGreaterEqual(len(calls), 4)

    def test_pause_and_wait_during_stream_open_waits_for_real_release(self):
        opening = threading.Event()
        allow_open = threading.Event()
        streams = []

        class SlowStream(_FakeStream):
            def start(self):
                opening.set()
                allow_open.wait(2.0)
                self.started = True

        class FakeSoundDevice:
            @staticmethod
            def query_devices(device, kind):
                return {"default_samplerate": 16000}

            @staticmethod
            def InputStream(**_kwargs):
                stream = SlowStream()
                streams.append(stream)
                return stream

        detector = wake.WakeWordDetector(Path("fake.onnx"), lambda: None)
        detector._load_model = lambda: setattr(detector, "_model", _FakeWakeModel([]))
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSoundDevice()}):
            detector.start()
            self.assertTrue(opening.wait(1.0))
            result = []
            waiter = threading.Thread(target=lambda: result.append(detector.pause_and_wait(2.0)))
            waiter.start()
            time.sleep(0.05)
            self.assertTrue(waiter.is_alive(), "pause must not acknowledge before PortAudio closes")
            allow_open.set()
            waiter.join(timeout=2.0)
            self.assertEqual(result, [True])
            self.assertTrue(streams[0].closed)
            detector.stop()
            detector.join(timeout=2.0)
        self.assertFalse(detector.is_alive())

    def test_two_consecutive_scores_are_required_to_trigger(self):
        streams = []

        class FakeSoundDevice:
            @staticmethod
            def query_devices(device, kind):
                return {"default_samplerate": 16000}

            @staticmethod
            def InputStream(**_kwargs):
                stream = _FakeStream()
                streams.append(stream)
                return stream

        hits = []
        fake_model = _FakeWakeModel([0.9, 0.0, 0.9, 0.9])
        detector = wake.WakeWordDetector(Path("fake.onnx"), lambda: hits.append(True), threshold=0.55)
        detector._load_model = lambda: setattr(detector, "_model", fake_model)
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSoundDevice()}):
            detector.start()
            self.assertTrue(detector.wait_until_ready(2.0))
            deadline = time.time() + 2.0
            while not hits and time.time() < deadline:
                time.sleep(0.01)
            detector.stop()
            detector.join(timeout=2.0)
        self.assertEqual(hits, [True])
        self.assertEqual(fake_model.resets, 1)


if __name__ == "__main__":
    unittest.main()
