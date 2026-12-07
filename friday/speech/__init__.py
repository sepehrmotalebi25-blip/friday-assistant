"""Speech package: recognition, synthesis and wake word."""
from __future__ import annotations

from .stt import (
    MicrophoneError,
    Recorder,
    SttError,
    Transcriber,
    Transcription,
    list_input_devices,
    microphone_available,
    whisper_available,
)
from .tts import SpeechEngine, SapiWorker, VoiceInfo, clean_for_speech
from .wake import WakeWordDetector, engine_available as wake_engine_available, status as wake_status

__all__ = [
    "MicrophoneError",
    "Recorder",
    "SttError",
    "Transcriber",
    "Transcription",
    "list_input_devices",
    "microphone_available",
    "whisper_available",
    "SpeechEngine",
    "SapiWorker",
    "VoiceInfo",
    "clean_for_speech",
    "WakeWordDetector",
    "wake_engine_available",
    "wake_status",
]
