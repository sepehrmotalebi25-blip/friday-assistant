"""Offline wake-word detection with an imported openWakeWord ONNX model.

Friday's custom classifier is imported by the user; the two shared ONNX feature
extractors are downloaded once from the official openWakeWord release. Detection
runs on the wake-word model itself, not on speech transcription.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

try:  # numpy is required at runtime but must not break the settings dialog
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    np = None  # type: ignore

from .. import discovery

FRAME_MS = 80
SAMPLE_RATE = 16000
_COOLDOWN_SECONDS = 1.5


class WakeWordError(RuntimeError):
    pass


def engine_available() -> tuple[bool, str]:
    """Is the openWakeWord runtime importable?"""
    try:
        import openwakeword  # noqa: F401
        from openwakeword.model import Model  # noqa: F401
    except Exception as exc:
        return False, f"openWakeWord is not installed: {exc}"
    return True, ""


def status(settings) -> dict:
    ok, reason = engine_available()
    models = discovery.discover_wake_models(settings)
    selected = settings.get_str("wake.model") if settings is not None else ""
    model_path = models.get(selected) if selected else (next(iter(models.values())) if models else None)
    features_dir = discovery.find_openwakeword_feature_dir(settings)
    return {
        "engine_available": ok,
        "engine_error": reason,
        "models": {name: str(path) for name, path in models.items()},
        "selected": selected,
        "model_path": str(model_path) if model_path else "",
        "installed": model_path is not None and Path(model_path).is_file(),
        "features_dir": str(features_dir) if features_dir else "",
        "features_available": features_dir is not None,
        "enabled": settings.get_bool("wake.enabled", False) if settings is not None else False,
    }


class WakeWordDetector(threading.Thread):
    """Listens continuously and calls ``on_detect`` when the word is heard."""

    def __init__(
        self,
        model_path: Path,
        on_detect: Callable[[], None],
        threshold: float = 0.55,
        device: int | str | None = None,
        on_error: Callable[[str], None] | None = None,
        feature_dir: Path | None = None,
    ) -> None:
        super().__init__(name="friday-wake", daemon=True)
        self.model_path = Path(model_path)
        self.feature_dir = Path(feature_dir) if feature_dir else self.model_path.parent / "features"
        self.on_detect = on_detect
        self.on_error = on_error
        self.threshold = max(0.05, min(0.99, float(threshold)))
        self.device = device
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._resume_event = threading.Event()
        self._resume_event.set()
        self._ready_event = threading.Event()
        self._paused_ack = threading.Event()
        self._stream_closed = threading.Event()
        self._stream_closed.set()
        self._stream_lock = threading.RLock()
        self._stream = None
        self._model = None
        self._last_hit = 0.0
        self._candidate_hits = 0
        self.last_error = ""
        self.last_score = 0.0

    def stop(self) -> None:
        self._stop_event.set()
        self._resume_event.set()

    def wait_until_ready(self, timeout: float = 5.0) -> bool:
        """Wait until the model and microphone listener are ready or have failed."""
        return self._ready_event.wait(max(0.0, timeout)) and not bool(self.last_error)

    def pause_and_wait(self, timeout: float = 3.0) -> bool:
        """Pause detection and acknowledge only after PortAudio has closed the stream."""
        self._pause_event.set()
        self._resume_event.clear()
        if not self.is_alive():
            self._paused_ack.set()
            return True
        return self._paused_ack.wait(max(0.0, timeout))

    def resume(self) -> None:
        """Resume detection, reopening the microphone stream when needed."""
        self._paused_ack.clear()
        self._pause_event.clear()
        self._resume_event.set()

    def _load_model(self) -> None:
        ok, reason = engine_available()
        if not ok:
            raise WakeWordError(reason)
        if not self.model_path.is_file():
            raise WakeWordError(f"Wake model not found: {self.model_path}")
        from openwakeword.model import Model

        try:
            framework = "tflite" if self.model_path.suffix.lower() == ".tflite" else "onnx"
            if framework == "onnx":
                melspec_path = self.feature_dir / "melspectrogram.onnx"
                embedding_path = self.feature_dir / "embedding_model.onnx"
                missing = [path.name for path in (melspec_path, embedding_path) if not path.is_file()]
                if missing:
                    raise WakeWordError(
                        "OpenWakeWord feature files are missing: " + ", ".join(missing)
                        + ". Open Settings > Downloads and install 'OpenWakeWord ONNX feature models'."
                    )
                self._model = Model(
                    wakeword_models=[str(self.model_path)],
                    inference_framework="onnx",
                    melspec_model_path=str(melspec_path),
                    embedding_model_path=str(embedding_path),
                )
            else:
                self._model = Model(
                    wakeword_models=[str(self.model_path)],
                    inference_framework=framework,
                )
        except Exception as exc:
            raise WakeWordError(f"Wake-word model could not be loaded: {exc}") from exc

    def run(self) -> None:
        try:
            import sounddevice as sd
        except Exception as exc:  # pragma: no cover
            self._fail(f"sounddevice is not installed: {exc}")
            return
        try:
            self._load_model()
        except WakeWordError as exc:
            self._fail(str(exc))
            return

        frames = int(SAMPLE_RATE * FRAME_MS / 1000)
        open_failures = 0
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                self._paused_ack.set()
                self._ready_event.set()
                self._resume_event.wait(0.1)
                continue

            stream = None
            try:
                stream = sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=frames,
                    device=self.device,
                )
                with self._stream_lock:
                    self._stream = stream
                    self._stream_closed.clear()
                stream.start()
                open_failures = 0
                self.last_error = ""
                self._ready_event.set()

                while not self._stop_event.is_set() and not self._pause_event.is_set():
                    try:
                        data, overflowed = stream.read(frames)
                    except Exception as exc:
                        self._fail(f"Wake-word microphone read failed: {exc}")
                        break
                    if overflowed:
                        self._candidate_hits = 0
                        continue
                    audio = np.asarray(data, dtype=np.int16).reshape(-1)
                    if audio.size == 0 or self._model is None:
                        continue
                    try:
                        scores = self._model.predict(audio)
                    except Exception as exc:  # pragma: no cover
                        self._fail(f"Wake-word prediction failed: {exc}")
                        break
                    if not scores:
                        self._candidate_hits = 0
                        continue
                    score = max(float(value) for value in scores.values())
                    self.last_score = score
                    now = time.monotonic()
                    if score >= self.threshold:
                        self._candidate_hits += 1
                    else:
                        self._candidate_hits = 0
                    if (
                        self._candidate_hits >= 2
                        and now - self._last_hit >= _COOLDOWN_SECONDS
                    ):
                        self._last_hit = now
                        self._candidate_hits = 0
                        try:
                            self._model.reset()
                        except Exception:  # pragma: no cover
                            pass
                        try:
                            self.on_detect()
                        except Exception:  # pragma: no cover - never kill the listener
                            pass
            except Exception as exc:
                open_failures += 1
                self.last_error = f"Could not open the microphone for wake-word detection: {exc}"
                # USB/Bluetooth devices occasionally report a transient busy error
                # while the PTT recorder is releasing the device. Retry briefly.
                if open_failures >= 12 and not self._pause_event.is_set():
                    self._fail(self.last_error)
                    return
                self._stop_event.wait(min(0.5, 0.12 + open_failures * 0.025))
            finally:
                if stream is not None:
                    try:
                        stream.stop()
                    except Exception:
                        pass
                    try:
                        stream.close()
                    except Exception:
                        pass
                    with self._stream_lock:
                        if self._stream is stream:
                            self._stream = None
                        self._stream_closed.set()

            if self._pause_event.is_set() and not self._stop_event.is_set():
                # A pause is acknowledged only after the finally block has closed
                # the device handle, including when a pause arrived during open().
                self._paused_ack.set()
                self._ready_event.set()
                while self._pause_event.is_set() and not self._stop_event.is_set():
                    self._resume_event.wait(0.1)

        self._stream_closed.set()
        self._ready_event.set()

    def _fail(self, message: str) -> None:
        self.last_error = message
        self._ready_event.set()
        self._stream_closed.set()
        if self.on_error is not None:
            try:
                self.on_error(message)
            except Exception:  # pragma: no cover
                pass
