"""Friday's orchestration layer: hearing, thinking, acting and speaking.

The assistant owns no widgets. It exposes plain callbacks (state changes,
transcript lines, alerts) so the interface can subscribe to it, and it is fully
usable - and testable - without a GUI.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from . import discovery, intents, logging_setup
from .actions import ActionContext, ActionRequest, ActionResult, build_registry
from .monitoring.alerts import Alert
from .speech import Recorder, SpeechEngine, Transcriber
from .speech import stt as stt_module

log = logging_setup.get("assistant")

STATE_IDLE = "idle"
STATE_LISTENING = "listening"
STATE_THINKING = "thinking"
STATE_SPEAKING = "speaking"
STATE_ERROR = "error"

#: Actions that always ask before they run.
CONFIRM_ACTIONS = frozenset({"app.close"})


class Assistant:
    def __init__(
        self,
        settings,
        voice,
        speech: SpeechEngine,
        router,
        snapshot_provider: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.settings = settings
        self.voice = voice
        self.speech = speech
        self.router = router
        self.snapshot_provider = snapshot_provider

        self.registry = build_registry(
            ActionContext(settings=settings, snapshot_provider=self._snapshot)
        )
        self.recorder = Recorder(
            device=self._microphone_device(),
            silence_threshold=settings.get_float("speech.silence_threshold", 0.012),
        )
        self._transcriber: Transcriber | None = None
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="friday-work")
        self._state = STATE_IDLE
        self._lock = threading.RLock()
        self._pending: tuple[ActionRequest, str] | None = None
        self._wake = None
        self._wake_session_paused = False
        self._wake_session_lock = threading.RLock()
        self._wake_resume_worker = False
        self._monitor_stop = threading.Event()
        self._shutdown_event = threading.Event()
        self._history: list[dict[str, str]] = []
        self.language = "en"
        self.last_transcript = ""
        self.last_error = ""
        self._stt_note = ""
        self._stt_note_shown = False
        self._hold_mode = False

        # Callbacks the UI replaces.
        self.on_state: Callable[[str], None] = lambda _state: None
        self.on_message: Callable[[str, str], None] = lambda _role, _text: None
        self.on_level: Callable[[float], None] = lambda _level: None
        self.on_alert: Callable[[str, str], None] = lambda _severity, _text: None

    # ----------------------------------------------------------------- state
    @property
    def state(self) -> str:
        return self._state

    def _set_state(self, state: str) -> None:
        with self._lock:
            if self._state == state:
                return
            self._state = state
        try:
            self.on_state(state)
        except Exception:  # pragma: no cover - UI callbacks must not break us
            log.exception("state callback failed")

    def _emit(self, role: str, text: str) -> None:
        try:
            self.on_message(role, text)
        except Exception:  # pragma: no cover
            log.exception("message callback failed")

    def _snapshot(self) -> dict[str, Any]:
        if self.snapshot_provider is None:
            return {}
        try:
            return self.snapshot_provider() or {}
        except Exception:  # pragma: no cover
            return {}

    def _microphone_device(self) -> int | None:
        raw = self.settings.get_str("speech.microphone").strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    @property
    def history(self) -> list[dict[str, str]]:
        return list(self._history)

    def clear_history(self) -> None:
        self._history.clear()

    # -------------------------------------------------------------- language
    def preferred_language(self) -> str:
        """Preferred language for replies, never for microphone recognition."""
        setting = self.settings.get_str("assistant.reply_language", "auto").lower()
        return setting if setting in ("en", "fa") else "auto"

    def _resolve_language(self, text: str) -> str:
        preferred = self.preferred_language()
        if preferred != "auto":
            return preferred
        return intents.detect_language(text)

    def line(self, key: str, language: str, **fields: Any) -> str:
        if not key:
            return ""
        return self.voice.pick(key, language, **fields)

    # ----------------------------------------------------------------- speaking
    def say(self, text: str, speak: bool | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        self._emit("friday", text)
        should_speak = (
            self.settings.get_bool("tts.speak_replies", True) if speak is None else speak
        )
        if not should_speak or not text:
            return
        self._set_state(STATE_SPEAKING)
        try:
            started = self.speech.speak(text)
        except Exception as exc:  # keep a TTS backend failure from killing the assistant thread
            started = False
            try:
                self.speech.last_error = str(exc)
            except Exception:
                pass
            log.exception("text-to-speech raised an exception")
        if started is False:
            detail = str(getattr(self.speech, "last_error", "") or "No speech engine is available.")
            log.warning("text-to-speech could not start: %s", detail)
            self._emit("system", f"Voice output is unavailable: {detail}")
            self._set_state(STATE_IDLE)
            return
        threading.Thread(
            target=self._watch_speaking,
            args=(max(3.0, len(text) / 9.0),),
            name="friday-speech-watch",
            daemon=True,
        ).start()

    def startup_greeting(self, language: str | None = None) -> str:
        """Speak one short startup greeting. Called from a background thread by the UI."""
        selected = (language or self.preferred_language()).lower()
        if selected == "auto" or selected not in ("en", "fa"):
            selected = "en"
        message = self.line("startup", selected) or "Friday is ready."
        self.say(message, speak=True)
        return message

    def _watch_speaking(self, expected_seconds: float) -> None:
        deadline = time.time() + min(90.0, expected_seconds * 3 + 5)
        time.sleep(0.2)
        while time.time() < deadline:
            if not self.speech.speaking:
                break
            time.sleep(0.12)
        if self._state == STATE_SPEAKING:
            self._set_state(STATE_IDLE)

    def stop_speaking(self) -> None:
        self.speech.stop()
        if self._state == STATE_SPEAKING:
            self._set_state(STATE_IDLE)

    # ------------------------------------------------------------------ input
    def submit(self, text: str, source: str = "text") -> None:
        """Queue a text utterance for processing (never blocks the caller)."""
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._executor.submit(self._process_safe, cleaned, source)

    def _process_safe(self, text: str, source: str) -> None:
        try:
            self._process(text, source)
        except Exception as exc:  # noqa: BLE001 - keep the assistant alive
            log.exception("processing failed")
            self.last_error = str(exc)
            language = self._resolve_language(text)
            self.say(self.line("unsupported", language) or "Something went wrong.", speak=False)
            self._set_state(STATE_IDLE)

    def _process(self, text: str, source: str) -> None:
        language = self._resolve_language(text)
        self.language = language
        self.last_transcript = text
        self._emit("you", text)

        if self._pending is not None:
            if intents.is_yes(text):
                request, _prompt = self._pending
                self._pending = None
                self._run_action(request, language)
                return
            if intents.is_no(text):
                self._pending = None
                self.say(self.line("cancelled", language) or "Cancelled.")
                self._set_state(STATE_IDLE)
                return
            self._pending = None

        intent = intents.parse(text)
        if intent.is_action and intent.action is not None:
            self._handle_action(intent, language)
            return
        if intent.kind == "smalltalk":
            self._handle_smalltalk(intent.key, language)
            return
        self._handle_chat(text, language)

    # ----------------------------------------------------------------- actions
    def _handle_action(self, intent: intents.Intent, language: str) -> None:
        request = intent.action
        assert request is not None
        spec = self.registry.get(request.name)
        if spec is None:
            self.say(self.line("unsupported", language) or "That is not something I can do.")
            self._set_state(STATE_IDLE)
            return
        if request.name in CONFIRM_ACTIONS:
            self._pending = (request, request.name)
            target = dict(request.params).get("app", "")
            base = self.line("closing", language, name=target) if target else ""
            prompt = (base + " " + (self.line("confirmation_needed", language) or "")).strip()
            self.say(prompt or "Confirm and I'll do it.", speak=True)
            self._set_state(STATE_IDLE)
            return
        self._run_action(request, language)

    def run_action(self, request: ActionRequest, language: str = "en") -> ActionResult:
        """Execute one validated request (also used by the UI's quick buttons)."""
        self._set_state(STATE_THINKING)
        result = self.registry.dispatch(request)
        self._emit_result(request, result, language)
        return result

    def _run_action(self, request: ActionRequest, language: str) -> None:
        self._set_state(STATE_THINKING)
        result = self.registry.dispatch(request)
        self._emit_result(request, result, language)

    def _emit_result(self, request: ActionRequest, result: ActionResult, language: str) -> None:
        fields = dict(result.speech_fields)
        charging = result.data.get("charging") if isinstance(result.data, dict) else None
        if charging is not None and "charging" in fields:
            fields["charging"] = (
                self.voice.pick("battery_charging_suffix", language) if charging else ""
            )

        if result.ok:
            text = self.line(result.speech_key, language, **fields)
            if not text:
                text = result.detail or "Done."
        else:
            text = self.line(result.speech_key, language, **fields)
            if not text:
                text = self.line("unsupported", language) or "I couldn't do that."
            if result.needs_admin:
                text = (
                    self.line("wifi_needs_admin", language)
                    if request.name.startswith("wifi")
                    else self.line("bluetooth_needs_admin", language)
                    or text
                )
        if result.detail:
            log.info("action %s -> %s (%s)", request.name, result.ok, result.detail)
        self._history.append({"role": "user", "content": f"[{request.name}] {dict(request.params)}"})
        self._history.append({"role": "assistant", "content": text})
        self.say(text)
        self._set_state(STATE_IDLE)

    # -------------------------------------------------------------- smalltalk
    def _handle_smalltalk(self, key: str, language: str) -> None:
        if key == "joke":
            text = self.voice.joke(language) or self.line("capabilities", language)
        else:
            text = self.line(key, language)
        if not text:
            text = self.line("unsupported", language) or "I'm here."
        self.say(text)
        self._set_state(STATE_IDLE)

    # -------------------------------------------------------------------- chat
    def _handle_chat(self, text: str, language: str) -> None:
        if self.router is None:
            self.say(self.line("offline", language) or "I need a language model for that.")
            self._set_state(STATE_IDLE)
            return
        if self.router.provider() == "cloud" and not self.settings.get_bool("ai.cloud_consent", False):
            self.say(
                self.line("cloud_consent_required", language)
                or "Cloud answers are disabled in Settings."
            )
            self._set_state(STATE_IDLE)
            return

        self._set_state(STATE_THINKING)
        history = list(self._history) + [{"role": "user", "content": text}]
        try:
            reply = self.router.reply(history, language)
        except Exception as exc:  # AIError and anything unexpected
            detail = str(exc)
            self.last_error = detail
            self._history.append({"role": "user", "content": text})
            message = self.line("ai_error", language, detail=detail) or f"That failed: {detail}"
            self.say(message)
            self._set_state(STATE_IDLE)
            return

        self._history.append({"role": "user", "content": text})
        self._history.append({"role": "assistant", "content": reply})
        self._trim_history()
        self.say(reply)

    def _trim_history(self, limit: int = 24) -> None:
        if len(self._history) > limit:
            del self._history[:-limit]

    # ---------------------------------------------------------------- listening
    def _ensure_transcriber(self) -> Transcriber | None:
        # English-only .en checkpoints are forced to English. Multilingual
        # checkpoints use Whisper's automatic language detection (including fa).
        model_id, model_path, note = discovery.pick_whisper_model(self.settings, "auto")
        language_setting = "en" if discovery.is_english_only(str(model_id)) else "auto"
        if note and note != self._stt_note:
            self._stt_note = note
            log.warning("speech model: %s", note)
        if self._transcriber is not None and self._transcriber.loaded:
            if model_path is not None and Path(model_path) == self._transcriber.model_path:
                self._transcriber.language = language_setting
                return self._transcriber
            self._transcriber.unload()
            self._transcriber = None
        if model_path is None:
            self.last_error = (
                "No speech recognition model is installed. Open Settings → Downloads and "
                "install a Whisper checkpoint. Choose a multilingual model (Tiny, Base or Small) "
                "for automatic Persian/English detection, or a .en model for English-only input."
            )
            return None
        self._transcriber = Transcriber(
            model_path,
            language=language_setting,
            compute_type=self.settings.get_str("speech.compute_type", "int8") or "int8",
            cpu_threads=self.settings.get_int("speech.cpu_threads", 0),
            beam_size=self.settings.get_int("speech.beam_size", 2),
        )
        return self._transcriber
    def toggle_listening(self) -> bool:
        """Hotkey/tray behaviour: start listening, or finish the current utterance."""
        if self.recorder.is_recording:
            self.stop_listening()
            return False
        return self.start_listening(hold=False)

    def start_listening(self, hold: bool = False) -> bool:
        """Begin recording.

        ``hold=True`` is true push-to-talk (the button is held): recording ends only when
        the button is released. ``hold=False`` ends automatically after the speaker stops.
        """
        if self.recorder.is_recording:
            return True
        # Never record Friday's own voice: cut speech off the moment the user wants to talk.
        if self.speech.speaking or self._state == STATE_SPEAKING:
            self.stop_speaking()
        # Wake-word detection owns the microphone continuously. Acknowledge a
        # completed stream close before opening the recorder for push-to-talk.
        if not self._pause_wake_for_interaction():
            message = self.last_error or "Wake-word listener could not release the microphone."
            self._emit("system", message)
            self._set_state(STATE_ERROR)
            return False
        self._hold_mode = bool(hold)
        try:
            self.recorder.start()
        except Exception as exc:  # MicrophoneError
            self.last_error = str(exc)
            self.say(str(exc), speak=False)
            self._set_state(STATE_ERROR)
            self._schedule_wake_resume()
            return False
        self._set_state(STATE_LISTENING)
        self._monitor_stop.clear()
        threading.Thread(target=self._watch_input, name="friday-listen-watch", daemon=True).start()
        return True

    def _watch_input(self) -> None:
        silence_ms = self.settings.get_int("speech.silence_timeout_ms", 1400)
        max_seconds = self.settings.get_int("speech.max_utterance_seconds", 25)
        no_speech_seconds = float(self.settings.get_int("speech.no_speech_timeout_seconds", 8))
        hold = self._hold_mode
        while not self._monitor_stop.is_set() and self.recorder.is_recording:
            try:
                self.on_level(self.recorder.level)
            except Exception:  # pragma: no cover
                pass
            recorded = self.recorder.recorded_seconds()
            if recorded >= max_seconds:
                self.stop_listening()
                return
            if not hold:
                if self.recorder.heard_speech:
                    # Only count silence AFTER the person started talking, so a slow start
                    # (or a quiet microphone) no longer ends the recording prematurely.
                    if self.recorder.silent_seconds() * 1000 >= silence_ms:
                        self.stop_listening()
                        return
                elif recorded >= no_speech_seconds:
                    self.stop_listening()
                    return
            time.sleep(0.08)
        try:
            self.on_level(0.0)
        except Exception:  # pragma: no cover
            pass

    def cancel_listening(self) -> None:
        self._monitor_stop.set()
        self.recorder.cancel()
        if self._state == STATE_LISTENING:
            self._set_state(STATE_IDLE)
        self._schedule_wake_resume()

    def stop_listening(self) -> None:
        self._monitor_stop.set()
        if not self.recorder.is_recording:
            return
        heard = self.recorder.heard_speech
        peak = self.recorder.peak
        samples = self.recorder.stop()
        try:
            self.on_level(0.0)
        except Exception:  # pragma: no cover
            pass
        self._set_state(STATE_THINKING)
        self._executor.submit(self._transcribe_and_process, samples, heard, peak)

    def _transcribe_and_process(self, samples, heard: bool = True, peak: float = 1.0) -> None:
        try:
            self._transcribe_and_process_impl(samples, heard, peak)
        finally:
            # Keep wake paused until the transcript has been processed and any
            # spoken reply has finished, then return to the idle detector.
            self._schedule_wake_resume()

    def _transcribe_and_process_impl(self, samples, heard: bool = True, peak: float = 1.0) -> None:
        language = self._resolve_language("")
        try:
            length = len(samples)
        except TypeError:  # pragma: no cover
            length = 1
        if length < int(0.25 * stt_module.WHISPER_RATE):
            self.say(self.line("not_heard", language) or "I didn't catch that.", speak=False)
            self._set_state(STATE_IDLE)
            return
        if peak < 0.002:
            # Nothing but digital silence: say what is actually wrong instead of "not heard".
            self.say(
                "The microphone is sending no sound. Check the input device in Settings, "
                "Voice, and Windows Privacy, Microphone.",
                speak=False,
            )
            self._set_state(STATE_IDLE)
            return
        transcriber = self._ensure_transcriber()
        if transcriber is None:
            self.say(self.last_error or "Speech recognition is not available.", speak=False)
            self._set_state(STATE_IDLE)
            return
        if self._stt_note and not self._stt_note_shown:
            self._stt_note_shown = True
            self._emit("system", self._stt_note)
        try:
            result = transcriber.transcribe(samples)
        except stt_module.SttError as exc:
            self.last_error = str(exc)
            self.say(str(exc), speak=False)
            self._set_state(STATE_IDLE)
            return
        text = (result.text or "").strip()
        detected = "en"  # never infer a Persian voice-input mode
        if not text:
            self.say(self.line("not_heard", "en") or "I didn't catch that.")
            self._set_state(STATE_IDLE)
            return
        # A multilingual model can occasionally emit non-Latin script despite the
        # forced English decoding. Reject that transcript rather than treating
        # spoken Persian as a supported command language. Typed Persian remains
        # fully supported by the chat box.
        if any("\u0600" <= char <= "\u06ff" for char in text):
            self.say(
                "I can only listen to spoken English. You can still type in Persian in the chat.",
                speak=True,
            )
            self._set_state(STATE_IDLE)
            return
        log.info("heard (%s): %s", detected, text)
        self._process_safe(text, "voice")

    # -------------------------------------------------------------- wake word
    def wake_status(self) -> dict[str, Any]:
        from .speech import wake

        data = wake.status(self.settings)
        data["running"] = bool(self._wake is not None and self._wake.is_alive())
        return data

    def enable_wake_word(self) -> tuple[bool, str]:
        from .speech import wake

        state = wake.status(self.settings)
        if not state["engine_available"]:
            return False, state["engine_error"] or "The wake-word engine is not installed."
        if not state["installed"]:
            selected = str(state.get("selected") or "")
            if selected:
                return False, (
                    f"The selected wake-word model '{selected}' is not installed. "
                    "Choose an installed model or import a model in Settings > Wake Word."
                )
            return False, "No wake-word model is installed yet. Open Settings > Wake Word > Import model and select Friday.onnx."
        if not state.get("features_available", False):
            return False, (
                "OpenWakeWord's ONNX feature files are missing. Open Settings > Downloads "
                "and install 'OpenWakeWord ONNX feature models' first."
            )
        selected_path = Path(state["model_path"]).resolve()
        threshold = self.settings.get_float("wake.threshold", 0.55)
        device = self._microphone_device()
        existing = self._wake
        if existing is not None and existing.is_alive():
            same_config = (
                Path(getattr(existing, "model_path", "")).resolve() == selected_path
                and abs(float(getattr(existing, "threshold", -1)) - threshold) < 0.0001
                and getattr(existing, "device", object()) == device
            )
            if same_config and not self._wake_session_paused:
                return True, "Wake word is already listening."
            self.disable_wake_word()
            if existing.is_alive():
                return False, "The previous wake listener did not release the microphone. Try again."
        detector = wake.WakeWordDetector(
            selected_path,
            on_detect=self._on_wake_detected,
            threshold=threshold,
            device=device,
            on_error=self._on_wake_error,
            feature_dir=Path(state["features_dir"]),
        )
        detector.start()
        self._wake = detector
        return True, "Wake word listening."

    def disable_wake_word(self) -> None:
        with self._wake_session_lock:
            detector = self._wake
            self._wake = None
            self._wake_session_paused = False
        if detector is not None:
            detector.stop()
            join = getattr(detector, "join", None)
            if callable(join) and detector.is_alive():
                join(timeout=3.0)
                if detector.is_alive():
                    log.warning("wake-word listener did not stop within three seconds")

    def _pause_wake_for_interaction(self) -> bool:
        """Pause wake detection and wait until it has really closed its mic stream."""
        with self._wake_session_lock:
            detector = self._wake
            if detector is None or not detector.is_alive():
                self._wake_session_paused = False
                return True
            if self._wake_session_paused:
                return True
            pause = getattr(detector, "pause_and_wait", None)
            if not callable(pause):
                self.last_error = "The installed wake listener cannot safely share the microphone."
                return False
            try:
                paused = bool(pause(timeout=3.0))
            except Exception as exc:
                self.last_error = f"Could not pause wake-word detection: {exc}"
                log.exception("wake-word pause failed")
                return False
            if not paused:
                self.last_error = "Wake-word detection did not release the microphone in time."
                return False
            self._wake_session_paused = True
            return True

    def _schedule_wake_resume(self) -> None:
        """Resume the idle wake listener after recording, thinking and speech end."""
        with self._wake_session_lock:
            if not self._wake_session_paused or self._wake_resume_worker:
                return
            self._wake_resume_worker = True
        threading.Thread(
            target=self._resume_wake_when_idle,
            name="friday-wake-resume",
            daemon=True,
        ).start()

    def _resume_wake_when_idle(self) -> None:
        deadline = time.monotonic() + 180.0
        try:
            while time.monotonic() < deadline and not self._shutdown_event.is_set():
                with self._wake_session_lock:
                    detector = self._wake
                    paused = self._wake_session_paused
                if not paused or detector is None:
                    return
                if (
                    self._state in (STATE_IDLE, STATE_ERROR)
                    and not self.recorder.is_recording
                    and not self.speech.speaking
                ):
                    resume = getattr(detector, "resume", None)
                    if callable(resume) and detector.is_alive():
                        try:
                            resume()
                        except Exception:
                            log.exception("wake-word listener resume failed")
                    with self._wake_session_lock:
                        if self._wake is detector:
                            self._wake_session_paused = False
                    return
                time.sleep(0.1)
            log.warning("wake-word listener stayed paused because the interaction did not return to idle")
        finally:
            with self._wake_session_lock:
                self._wake_resume_worker = False

    def _on_wake_detected(self) -> None:
        if self._state not in (STATE_IDLE,):
            return
        # Never block the detector thread: it must keep draining the microphone.
        threading.Thread(target=self._wake_sequence, name="friday-wake-reply", daemon=True).start()

    def _wake_sequence(self) -> None:
        if self._state not in (STATE_IDLE,):
            return
        if not self._pause_wake_for_interaction():
            self._emit("system", self.last_error or "Wake-word listener could not release the microphone.")
            self._set_state(STATE_ERROR)
            return
        language = self.preferred_language()
        language = "en" if language == "auto" else language
        hour = time.localtime().tm_hour
        key = "wake"
        if hour < 12:
            key = "wake_morning"
        elif hour >= 18:
            key = "wake_evening"
        self.say(self.line(key, language) or self.line("wake", language) or "Yes?")
        # Wait for the acknowledgement to finish, otherwise the microphone records it.
        deadline = time.time() + 6.0
        time.sleep(0.3)
        while time.time() < deadline and (self.speech.speaking or self._state == STATE_SPEAKING):
            time.sleep(0.1)
        time.sleep(0.15)
        if not self.start_listening(hold=False):
            self._schedule_wake_resume()

    def _on_wake_error(self, message: str) -> None:
        self.last_error = message
        log.warning("wake word error: %s", message)

    # ------------------------------------------------------------------ alerts
    def report_alert(self, alert: Alert) -> None:
        language = self.preferred_language()
        language = "en" if language == "auto" else language
        text = self.line(alert.speech_key, language, **alert.fields)
        if not text:
            return
        severity = alert.severity
        try:
            self.on_alert(severity, text)
        except Exception:  # pragma: no cover
            pass
        if self.settings.get_bool("tts.speak_alerts", True) and self._state == STATE_IDLE:
            self._set_state(STATE_SPEAKING)
            self.speech.speak(text)
            threading.Thread(
                target=self._watch_speaking,
                args=(max(4.0, len(text) / 9.0),),
                name="friday-alert-watch",
                daemon=True,
            ).start()

    # ---------------------------------------------------------------- lifecycle
    def warm_up_speech(self) -> None:
        """Load the recognition model in the background so the first press is fast."""
        if not self.settings.get_bool("speech.warm_up_on_start", True):
            return
        self._executor.submit(self._warm_up)

    def _warm_up(self) -> None:
        transcriber = self._ensure_transcriber()
        if transcriber is None:
            return
        try:
            transcriber.load()
            log.info("speech model ready: %s", transcriber.model_path)
        except Exception as exc:  # reported when the microphone is used
            self.last_error = str(exc)
            log.warning("speech model warm-up failed: %s", exc)

    def refresh(self) -> None:
        """Pick up settings changes (model, voice, microphone, thresholds)."""
        self.recorder.silence_threshold = self.settings.get_float("speech.silence_threshold", 0.012)
        self.recorder.device = self._microphone_device()
        if self._transcriber is not None:
            _model_id, expected, _note = discovery.pick_whisper_model(self.settings, "auto")
            language = "en" if discovery.is_english_only(str(_model_id)) else "auto"
            if expected is None or Path(expected) != self._transcriber.model_path:
                self._transcriber.unload()
                self._transcriber = None
            else:
                self._transcriber.language = language
                self._transcriber.compute_type = self.settings.get_str("speech.compute_type", "int8") or "int8"
        self._stt_note = ""
        self._stt_note_shown = False

    def shutdown(self) -> None:
        self._shutdown_event.set()
        self._monitor_stop.set()
        self.disable_wake_word()
        try:
            self.recorder.cancel()
        except Exception:  # pragma: no cover
            pass
        self._executor.shutdown(wait=False, cancel_futures=True)
        try:
            self.speech.shutdown()
        except Exception:  # pragma: no cover
            pass
