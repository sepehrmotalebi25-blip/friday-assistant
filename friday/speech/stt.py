"""Speech recognition with faster-whisper and microphone capture.

The Whisper model is loaded once and reused. ``local_files_only`` is always
set: the application never silently reaches the network to fetch a model, it
uses what is already on disk (downloading is an explicit action in Settings).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # optional at import time so the settings dialog can still open
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - numpy is a hard requirement at runtime
    np = None  # type: ignore

try:
    import sounddevice as sd  # type: ignore
except Exception:  # pragma: no cover - reported when the microphone is used
    sd = None

WHISPER_RATE = 16000

#: Languages Friday understands. Whisper's auto-detection is restricted to these,
#: because short commands ("open Chrome") are often mis-detected as some other language.
CANDIDATE_LANGUAGES = ("en",)


def is_english_only_model(model_path: str | Path) -> bool:
    """Return True for Whisper checkpoints explicitly marked English-only."""
    return Path(str(model_path)).name.lower().endswith(".en")


def _ensure_imports() -> None:
    """Retry the optional imports, so packages installed while Friday runs are picked up."""
    global np, sd
    if np is None:
        try:
            import numpy as _np  # type: ignore

            np = _np
        except Exception:  # pragma: no cover
            pass
    if sd is None:
        try:
            import sounddevice as _sd  # type: ignore

            sd = _sd
        except Exception:  # pragma: no cover
            pass


class SttError(RuntimeError):
    pass


class MicrophoneError(RuntimeError):
    pass


@dataclass
class Transcription:
    text: str
    language: str = ""
    duration: float = 0.0
    segments: int = 0


def whisper_available() -> tuple[bool, str]:
    _ensure_imports()
    try:
        import faster_whisper  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on the environment
        return False, f"faster-whisper is not installed: {exc}"
    if np is None:
        return False, "numpy is not installed."
    return True, ""


def microphone_available() -> tuple[bool, str]:
    _ensure_imports()
    if sd is None:
        return False, "sounddevice is not installed."
    if np is None:
        return False, "numpy is not installed."
    try:
        devices = sd.query_devices()
    except Exception as exc:  # pragma: no cover
        return False, f"No audio backend: {exc}"
    if not devices:
        return False, "No audio devices were found."
    return True, ""


def list_input_devices() -> list[dict[str, Any]]:
    _ensure_imports()
    if sd is None:
        return []
    result: list[dict[str, Any]] = []
    try:
        default_input = sd.default.device[0] if sd.default.device else None
        for index, device in enumerate(sd.query_devices()):
            channels = int(device.get("max_input_channels") or 0)
            if channels <= 0:
                continue
            result.append(
                {
                    "index": index,
                    "name": str(device.get("name") or f"Input {index}"),
                    "channels": channels,
                    "samplerate": int(device.get("default_samplerate") or WHISPER_RATE),
                    "default": index == default_input,
                }
            )
    except Exception:  # pragma: no cover
        return []
    return result


class Transcriber:
    """Lazily loaded, reused faster-whisper model."""

    def __init__(
        self,
        model_path: Path | str,
        language: str = "auto",
        compute_type: str = "int8",
        cpu_threads: int = 0,
        beam_size: int = 2,
    ) -> None:
        self.model_path = Path(model_path)
        self.language = language
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.beam_size = max(1, int(beam_size or 1))
        self._model = None
        self._lock = threading.RLock()
        self.last_error = ""

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            ok, reason = whisper_available()
            if not ok:
                raise SttError(reason)
            if not self.model_path.is_dir():
                raise SttError(f"Speech model folder not found: {self.model_path}")
            try:
                from faster_whisper import WhisperModel
            except Exception as exc:  # pragma: no cover
                raise SttError(f"faster-whisper could not be imported: {exc}") from exc
            try:
                self._model = WhisperModel(
                    str(self.model_path),
                    device="cpu",
                    compute_type=self.compute_type or "int8",
                    cpu_threads=max(0, int(self.cpu_threads or 0)),
                    local_files_only=True,
                )
            except Exception as exc:
                self._model = None
                raise SttError(f"Could not load the speech model: {exc}") from exc

    def unload(self) -> None:
        with self._lock:
            self._model = None

    @property
    def multilingual(self) -> bool:
        """True when the loaded model can transcribe more than English."""
        model = self._model
        if model is not None:
            value = getattr(model, "model", None)
            flag = getattr(value, "is_multilingual", None)
            if isinstance(flag, bool):
                return flag
        return not self.model_path.name.lower().endswith(".en")

    def _pick_language(self, model, audio) -> str | None:
        """Use the requested language, or auto-detect it for multilingual models."""
        selected = (self.language or "auto").strip().lower()
        if selected in ("", "auto"):
            return None
        if is_english_only_model(self.model_path):
            return "en"
        return selected

    def transcribe(self, samples, sample_rate: int = WHISPER_RATE) -> Transcription:
        _ensure_imports()
        if np is None:
            raise SttError("numpy is not installed.")
        audio = np.asarray(samples, dtype="float32").reshape(-1)
        if audio.size == 0:
            return Transcription("")
        if self.language in ("auto", "fa") and is_english_only_model(self.model_path):
            raise SttError("This checkpoint is English-only. Friday listens to spoken English; use typed chat for Persian.")
        if sample_rate != WHISPER_RATE:
            audio = _resample(audio, sample_rate, WHISPER_RATE)
        self.load()
        model = self._model
        if model is None:  # pragma: no cover - load() raises instead
            raise SttError("The speech model is not loaded.")
        try:
            language = self._pick_language(model, audio)
            segments, info = model.transcribe(
                audio,
                language=language,
                beam_size=self.beam_size,
                vad_filter=True,
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            pieces: list[str] = []
            count = 0
            for segment in segments:
                text = (segment.text or "").strip()
                if text:
                    pieces.append(text)
                count += 1
            detected = getattr(info, "language", "") or ""
        except Exception as exc:
            raise SttError(f"Transcription failed: {exc}") from exc
        return Transcription(
            text=" ".join(pieces).strip(),
            language=detected,
            duration=float(audio.size) / WHISPER_RATE,
            segments=count,
        )


def _resample(audio, source_rate: int, target_rate: int):
    if np is None or source_rate == target_rate or audio.size == 0:
        return audio
    ratio = target_rate / float(source_rate)
    target_length = max(1, int(round(audio.size * ratio)))
    source_index = np.linspace(0, audio.size - 1, num=target_length, dtype="float64")
    return np.interp(source_index, np.arange(audio.size), audio).astype("float32")


class Recorder:
    """Thread-safe push-to-talk recorder with adaptive VAD and complete shutdown.

    Stream lifetime operations are serialized separately from the callback data lock.
    PortAudio may deliver one final callback while ``stop()`` is returning; keeping the
    chunks attached until the stream has actually stopped preserves that last block.
    """

    def __init__(
        self,
        device: int | str | None = None,
        samplerate: int = WHISPER_RATE,
        block_ms: int = 20,
        silence_threshold: float = 0.012,
    ) -> None:
        self.device = device
        self.samplerate = samplerate
        self.block_ms = max(10, int(block_ms))
        self.silence_threshold = max(0.0005, float(silence_threshold))
        self._stream = None
        self._chunks: list[Any] = []
        self._lock = threading.RLock()
        self._stream_lock = threading.RLock()
        self._level = 0.0
        self._peak = 0.0
        self._started_at = 0.0
        self._last_loud = 0.0
        self._heard_speech = False
        self._noise_blocks: list[float] = []
        self._noise_floor = 0.0
        self._threshold = self.silence_threshold
        self._calibration_until = 0.0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._stream is not None

    @property
    def level(self) -> float:
        """Smoothed 0..1 input level for the waveform."""
        with self._lock:
            return min(1.0, self._level * 8.0)

    @property
    def heard_speech(self) -> bool:
        with self._lock:
            return self._heard_speech

    @property
    def speech_detected(self) -> bool:
        """Compatibility alias for the VAD speech flag."""
        return self.heard_speech

    @property
    def peak(self) -> float:
        with self._lock:
            return self._peak

    def start(self) -> None:
        _ensure_imports()
        if sd is None or np is None:
            raise MicrophoneError(
                "The microphone stack is not installed. Open Settings, Install Needed "
                "and install 'sounddevice' and 'numpy'."
            )
        with self._stream_lock:
            with self._lock:
                if self._stream is not None:
                    return
                self._chunks = []
                self._level = 0.0
                self._peak = 0.0
                self._heard_speech = False
                self._noise_blocks = []
                self._noise_floor = 0.0
                self._threshold = self.silence_threshold
                blocksize = max(160, int(self.samplerate * self.block_ms / 1000))
                now = time.monotonic()
                self._started_at = now
                self._last_loud = now
                self._calibration_until = now + 0.4
            stream = sd.InputStream(
                samplerate=self.samplerate,
                channels=1,
                dtype="float32",
                blocksize=blocksize,
                device=self.device,
                callback=self._callback,
            )
            with self._lock:
                self._stream = stream
            try:
                stream.start()
            except Exception as exc:
                try:
                    stream.close()
                except Exception:
                    pass
                with self._lock:
                    if self._stream is stream:
                        self._stream = None
                raise MicrophoneError(f"Could not open the microphone: {exc}") from exc

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if np is None:
            return
        block = np.asarray(indata, dtype="float32").reshape(-1).copy()
        if block.size == 0:
            return
        rms = float(np.sqrt(float(np.mean(block * block))))
        now = time.monotonic()
        with self._lock:
            self._chunks.append(block)
            self._level = 0.7 * self._level + 0.3 * rms
            self._peak = max(self._peak, rms)

            # During the short calibration window only quiet blocks may adjust the
            # noise floor. A loud first word is speech, never background noise.
            if now < self._calibration_until and rms < self.silence_threshold:
                if len(self._noise_blocks) < 20:
                    self._noise_blocks.append(rms)
                    self._noise_floor = sorted(self._noise_blocks)[len(self._noise_blocks) // 2]
                    self._threshold = max(0.003, min(self.silence_threshold, self._noise_floor * 3.0 + 0.002))
            elif len(self._noise_blocks) < 20 and rms < self.silence_threshold:
                self._noise_blocks.append(rms)
                self._noise_floor = sorted(self._noise_blocks)[len(self._noise_blocks) // 2]
                self._threshold = max(0.003, min(self.silence_threshold, self._noise_floor * 3.0 + 0.002))

            speech_threshold = max(self._threshold, self._noise_floor * 4.0 + 0.002)
            if rms >= speech_threshold:
                self._last_loud = now
                self._heard_speech = True

    def stop(self):
        """Stop and close the input stream, then return every captured sample."""
        with self._stream_lock:
            with self._lock:
                stream = self._stream
            if stream is not None:
                try:
                    stream.stop()
                except Exception:  # the device may already have stopped
                    pass
                try:
                    stream.close()
                except Exception:  # pragma: no cover
                    pass
            with self._lock:
                if self._stream is stream:
                    self._stream = None
                chunks = self._chunks
                self._chunks = []
            if np is None or not chunks:
                return np.zeros(0, dtype="float32") if np is not None else []
            return np.concatenate(chunks).astype("float32")

    def cancel(self) -> None:
        """Stop and discard a recording without racing the next recording."""
        with self._stream_lock:
            with self._lock:
                stream = self._stream
            if stream is not None:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
            with self._lock:
                if self._stream is stream:
                    self._stream = None
                self._chunks = []

    def silent_seconds(self) -> float:
        """Seconds of silence since the last speech. Zero until speech has begun."""
        with self._lock:
            if self._stream is None or not self._heard_speech:
                return 0.0
            return max(0.0, time.monotonic() - self._last_loud)

    def recorded_seconds(self) -> float:
        with self._lock:
            if self._stream is None:
                return 0.0
            return max(0.0, time.monotonic() - self._started_at)

