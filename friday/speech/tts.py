"""Speech output: Windows SAPI voices and optional downloaded Piper voices.

SAPI runs in a long-lived PowerShell worker (``tts_worker.ps1``) so the UI
thread never blocks and the voice engine is started once. Piper is a separate,
optional engine that the user installs from Settings; it is never assumed to be
present, and a downloaded ``.onnx`` voice is only ever used through Piper -
never described as a Windows voice.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import importlib.util
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave

try:  # winsound exists only on Windows; keeping import optional helps headless tests.
    import winsound  # type: ignore
except ImportError:  # pragma: no cover - non-Windows test hosts
    winsound = None  # type: ignore
from dataclasses import dataclass
from pathlib import Path

from .. import discovery, paths

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_MAX_SPOKEN_CHARS = 700
_LOG = logging.getLogger("friday.tts")


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    name: str
    engine: str
    language: str = ""
    gender: str = ""


def clean_for_speech(text: str, limit: int = _MAX_SPOKEN_CHARS) -> str:
    """Strip markup and emoji so the synthesiser reads natural sentences."""
    cleaned = re.sub(r"```.*?```", " ", text or "", flags=re.DOTALL)
    cleaned = re.sub(r"[*_`#>~|]+", " ", cleaned)
    cleaned = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", " ", cleaned)
    cleaned = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > limit:
        cut = cleaned[:limit]
        last_stop = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"), cut.rfind("。"))
        cleaned = cut[: last_stop + 1] if last_stop > limit // 2 else cut.rstrip() + "..."
    return cleaned


class TtsError(RuntimeError):
    pass


class SapiWorker:
    """Long-lived System.Speech process."""

    def __init__(self, script_path: Path | None = None) -> None:
        self._script = (
            Path(script_path)
            if script_path is not None
            else paths.resource_dir() / "speech" / "tts_worker.ps1"
        )
        self._process: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._ready = threading.Event()
        self._voices_event = threading.Event()
        self._voices: list[VoiceInfo] = []
        self._speaking = threading.Event()
        self._stopping = False
        self.last_error = ""
        self.active_voice = ""
        self._reader: threading.Thread | None = None

    # ------------------------------------------------------------- lifecycle
    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def speaking(self) -> bool:
        return self._speaking.is_set()

    def start(self) -> bool:
        with self._lock:
            if self.running:
                return True
            if not self._script.is_file():
                self.last_error = f"Speech worker missing: {self._script}"
                return False
            from ..actions import ps

            exe = ps.powershell_exe()
            if not exe:
                self.last_error = "PowerShell is not available."
                return False
            self._ready.clear()
            try:
                self._process = subprocess.Popen(
                    [
                        exe,
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(self._script),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=_NO_WINDOW,
                )
            except OSError as exc:
                self._process = None
                self.last_error = f"Could not start the speech worker: {exc}"
                return False
            self._reader = threading.Thread(
                target=self._read_loop, name="friday-tts-reader", daemon=True
            )
            self._reader.start()
        ready = self._ready.wait(25.0) and self.running
        if not ready:
            if self._process is not None and self._process.poll() is not None:
                self.last_error = (
                    "The Windows speech worker exited immediately "
                    f"(code {self._process.returncode}). Check that PowerShell and "
                    "System.Speech are available."
                )
            else:
                self.last_error = self.last_error or (
                    "The Windows speech worker did not become ready within 25 seconds."
                )
            self._kill_process()
        return ready

    def _kill_process(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.kill()
        except OSError:
            pass

    def _read_loop(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        for raw in process.stdout:
            # Windows PowerShell can prefix the first line with a UTF-8 byte-order mark.
            line = raw.strip().lstrip("\ufeff").strip()
            if not line:
                continue
            command, _, payload = line.partition("|")
            if command == "READY":
                self.active_voice = _decode(payload)
                self._ready.set()
            elif command == "VOICE":
                self.active_voice = _decode(payload)
            elif command == "VOICES":
                self._voices = _parse_voices(_decode(payload))
                self._voices_event.set()
            elif command == "END":
                self._speaking.clear()
            elif command == "STOPPED":
                self._speaking.clear()
            elif command == "ERROR":
                self.last_error = _decode(payload)
                self._speaking.clear()
        self._speaking.clear()

    def _send(self, command: str, text: str = "") -> bool:
        with self._lock:
            process = self._process
            if process is None or process.stdin is None or process.poll() is not None:
                self.last_error = "Speech worker is not running."
                return False
            payload = _encode(text)
            try:
                process.stdin.write(f"{command}\t{payload}\n")
                process.stdin.flush()
                return True
            except (OSError, ValueError) as exc:
                self.last_error = f"Speech worker write failed: {exc}"
                return False

    # ---------------------------------------------------------------- speech
    def speak(self, text: str) -> bool:
        cleaned = clean_for_speech(text)
        if not cleaned:
            return False
        if not self.start():
            return False
        self._speaking.set()
        if not self._send("SPEAK", cleaned):
            self._speaking.clear()
            return False
        return True

    def stop(self) -> None:
        self._send("STOP")
        self._speaking.clear()

    def set_rate(self, rate: int) -> None:
        self._send("RATE", str(max(-10, min(10, int(rate)))))

    def set_volume(self, volume: int) -> None:
        self._send("VOLUME", str(max(0, min(100, int(volume)))))

    def set_voice(self, name: str) -> bool:
        if not name:
            return False
        if not self.start():
            return False
        return self._send("VOICE", name)

    def voices(self) -> list[VoiceInfo]:
        if not self.start():
            return []
        self._voices_event.clear()
        if not self._send("LIST"):
            return list(self._voices)
        self._voices_event.wait(10.0)
        return list(self._voices)

    def shutdown(self) -> None:
        self._stopping = True
        self._send("EXIT")
        process = self._process
        if process is not None:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
        self._process = None


def _encode(text: str) -> str:
    if not text:
        return ""
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _decode(payload: str) -> str:
    if not payload:
        return ""
    try:
        return base64.b64decode(payload).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def _parse_voices(payload: str) -> list[VoiceInfo]:
    try:
        data = json.loads(payload or "[]")
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    voices: list[VoiceInfo] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        voices.append(
            VoiceInfo(
                id=name,
                name=name,
                engine="sapi",
                language=str(row.get("culture") or row.get("language") or ""),
                gender=str(row.get("gender") or ""),
            )
        )
    return voices


class PiperEngine:
    """Offline Piper synthesis with reliable Windows playback and diagnostics."""

    def __init__(
        self,
        exe: Path,
        voice_onnx: Path,
        config: Path | None = None,
        temp_dir: Path | None = None,
    ) -> None:
        self.exe = Path(exe)
        self.voice_onnx = Path(voice_onnx)
        self.config = Path(config) if config else self.voice_onnx.with_suffix(
            self.voice_onnx.suffix + ".json"
        )
        self.temp_dir = Path(temp_dir) if temp_dir else (paths.local_dir() / "Temp")
        self._python_module = self._can_use_active_python_module()
        self._synthesis_lock = threading.Lock()
        self._generation_lock = threading.RLock()
        self._generation = 0
        self._speaking = threading.Event()
        self._play_thread: threading.Thread | None = None
        self.last_error = ""

    @property
    def speaking(self) -> bool:
        return self._speaking.is_set()

    @staticmethod
    def _active_python_executable() -> Path:
        """Prefer python.exe over pythonw.exe for subprocess stdin/stdout pipes."""
        current = Path(sys.executable).resolve()
        if current.name.lower() == "pythonw.exe":
            console_python = current.with_name("python.exe")
            if console_python.is_file():
                return console_python
        return current

    def _can_use_active_python_module(self) -> bool:
        """Use the already-tested `python -m piper` path when it owns this CLI."""
        try:
            interpreter = self._active_python_executable()
            same_environment = self.exe.parent.resolve() == interpreter.parent
            return same_environment and importlib.util.find_spec("piper") is not None
        except (OSError, ImportError, ValueError):
            return False

    def _espeak_data_dir(self) -> Path | None:
        if self._python_module:
            return None  # The Python distribution ships/manages its own phonemizer data.
        candidates = (
            self.exe.parent / "espeak-ng-data",
            self.exe.parent.parent / "espeak-ng-data",
            self.exe.parent / "share" / "espeak-ng-data",
            self.exe.parent.parent / "share" / "espeak-ng-data",
        )
        for candidate in candidates:
            if candidate.is_dir():
                return candidate
        return None

    @property
    def available(self) -> bool:
        return (
            self.exe.is_file()
            and self.voice_onnx.is_file()
            and self.config is not None
            and self.config.is_file()
        )

    def _validate(self) -> bool:
        if winsound is None:
            self.last_error = "Windows audio playback (winsound) is unavailable."
            return False
        if not self.exe.is_file():
            self.last_error = f"Piper executable not found: {self.exe}"
            return False
        if not self.voice_onnx.is_file():
            self.last_error = f"Piper voice model not found: {self.voice_onnx}"
            return False
        if self.config is None or not self.config.is_file():
            expected = self.config or self.voice_onnx.with_suffix(self.voice_onnx.suffix + ".json")
            self.last_error = f"Piper voice configuration not found: {expected}"
            return False
        return True

    def speak(self, text: str) -> bool:
        cleaned = clean_for_speech(text)
        if not cleaned:
            self.last_error = "There is no text to speak."
            return False
        if not self._validate():
            return False

        try:
            self.temp_dir.mkdir(parents=True, exist_ok=True)
            fd, output_name = tempfile.mkstemp(
                prefix="friday-tts-", suffix=".wav", dir=str(self.temp_dir)
            )
            os.close(fd)
            output = Path(output_name)
        except OSError as exc:
            self.last_error = f"Could not create a temporary WAV file: {exc}"
            return False

        with self._generation_lock:
            self._generation += 1
            generation = self._generation
        # Interrupt an older utterance immediately; the new one replaces it.
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
        self._speaking.clear()

        command = (
            [str(self._active_python_executable()), "-m", "piper"]
            if self._python_module
            else [str(self.exe)]
        )
        argv = [
            *command,
            "-m",
            str(self.voice_onnx),
            "-c",
            str(self.config),
            "-f",
            str(output),
        ]
        espeak_data = self._espeak_data_dir()
        if espeak_data is not None:
            # Piper's Windows release resolves this beside piper.exe by default;
            # passing it explicitly also handles custom asset folder layouts.
            argv.extend(["--espeak_data", str(espeak_data)])

        try:
            env = os.environ.copy()
            # The child Python CLI must decode Persian stdin consistently on Windows.
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            with self._synthesis_lock:
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(self.voice_onnx.parent if self._python_module else self.exe.parent),
                    env=env,
                    creationflags=_NO_WINDOW,
                )
                try:
                    stdout, stderr = process.communicate(cleaned + "\n", timeout=120)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout, stderr = process.communicate()
                    raise TtsError("Piper took longer than 120 seconds to generate speech.")
        except (OSError, TtsError, subprocess.SubprocessError) as exc:
            output.unlink(missing_ok=True)
            self.last_error = f"Piper could not synthesize the text: {exc}"
            _LOG.exception("Piper synthesis failed")
            return False

        if process.returncode != 0:
            output.unlink(missing_ok=True)
            detail = (stderr or stdout or "No error details were returned.").strip()
            self.last_error = f"Piper exited with code {process.returncode}: {detail[:700]}"
            _LOG.error("%s", self.last_error)
            return False
        if not output.is_file() or output.stat().st_size <= 44:
            output.unlink(missing_ok=True)
            detail = (stderr or stdout or "Piper did not create a valid WAV file.").strip()
            self.last_error = f"Piper generated no usable audio: {detail[:500]}"
            _LOG.error("%s", self.last_error)
            return False
        try:
            with wave.open(str(output), "rb") as wav_file:
                if wav_file.getnframes() <= 0 or wav_file.getframerate() <= 0:
                    raise wave.Error("The WAV file contains no audio frames.")
        except (OSError, wave.Error) as exc:
            output.unlink(missing_ok=True)
            self.last_error = f"Piper created an invalid WAV file: {exc}"
            _LOG.error("%s", self.last_error)
            return False

        with self._generation_lock:
            if generation != self._generation:
                # A newer utterance (or Stop) replaced this one while it was being
                # synthesised. That is normal, not a failure worth reporting.
                output.unlink(missing_ok=True)
                self.last_error = ""
                return True
            self._speaking.set()

        self.last_error = ""
        self._play_thread = threading.Thread(
            target=self._play_wav,
            args=(output, generation),
            name="friday-piper-playback",
            daemon=True,
        )
        self._play_thread.start()
        _LOG.info("Piper generated %s using voice %s", output.name, self.voice_onnx.stem)
        return True

    def _play_wav(self, output: Path, generation: int) -> None:
        try:
            with self._generation_lock:
                if generation != self._generation:
                    return
            if winsound is None:
                raise RuntimeError("Windows audio playback is unavailable.")
            # Synchronous PlaySound runs on this background thread. That lets
            # Friday track the real Piper speaking state instead of clearing it
            # immediately after an asynchronous PlaySound call returns.
            winsound.PlaySound(str(output), winsound.SND_FILENAME)
        except Exception as exc:  # pragma: no cover - device-dependent
            self.last_error = f"Could not play Piper audio: {exc}"
            _LOG.exception("Piper audio playback failed")
        finally:
            output.unlink(missing_ok=True)
            with self._generation_lock:
                if generation == self._generation:
                    self._speaking.clear()

    def stop(self) -> None:
        with self._generation_lock:
            self._generation += 1
            self._speaking.clear()
        if winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except Exception:
                pass


class SpeechEngine:
    """Facade choosing between SAPI and Piper based on settings."""

    def __init__(self, settings) -> None:
        self.settings = settings
        self._sapi = SapiWorker()
        self._lock = threading.RLock()
        self._piper_engine: PiperEngine | None = None
        self._piper_signature: tuple[str, str, str] | None = None
        self.last_error = ""

    # ---------------------------------------------------------------- voices
    def sapi_voices(self) -> list[VoiceInfo]:
        return self._sapi.voices()

    def piper_voices(self) -> dict[str, tuple[Path, Path | None]]:
        return discovery.discover_piper_voices(self.settings)

    def voices(self) -> list[VoiceInfo]:
        voices = [v for v in self.sapi_voices() if v.engine == "sapi"]
        for stem, (_onnx, _config) in self.piper_voices().items():
            voices.append(
                VoiceInfo(
                    id=f"piper:{stem}",
                    name=f"{stem} (Piper)",
                    engine="piper",
                    language=_guess_language(stem),
                )
            )
        return voices

    # ---------------------------------------------------------------- speech
    def _persian_piper_voice(self) -> str:
        """Name of an installed Persian Piper voice (selected one first), or ''."""
        selected = self.settings.get_str("tts.piper_voice").strip()
        available = self.piper_voices()
        if selected and _guess_language(selected) == "Persian" and selected in available:
            return selected
        for stem in sorted(available):
            if _guess_language(stem) == "Persian":
                return stem
        return ""

    def speak(self, text: str) -> bool:
        engine = self.settings.get_str("tts.engine", "sapi").lower()
        persian = _contains_persian_script(text)

        if engine in {"piper", "piper_only"}:
            # When the selected Piper voice is Persian, automatically keep
            # English-only replies on the configured Windows SAPI voice.
            # This gives Friday a bilingual output path without making the
            # Persian voice attempt to pronounce every English response.
            selected = self.settings.get_str("tts.piper_voice").strip()
            if not selected:
                available = self.piper_voices()
                selected = sorted(available)[0] if available else ""
            if engine == "piper" and _guess_language(selected) == "Persian" and not persian:
                return self._sapi_speak(text)
            return self._piper_speak(text)

        # Engine is "sapi". Windows ships no Persian SAPI voice, so Persian text
        # would be read as silence. If a Persian Piper voice is installed, use it for
        # Persian text automatically instead of staying mute.
        if persian:
            voice = self._persian_piper_voice()
            if voice and discovery.find_piper_executable(self.settings) is not None:
                if self._piper_speak(text, voice_override=voice):
                    return True
                _LOG.warning("Persian Piper fallback failed: %s", self.last_error)
            elif not self._sapi_has_persian_voice():
                self.last_error = (
                    "No Persian voice is installed. Install the Piper engine and the "
                    "Persian voice (Amir) from Settings, Install Needed."
                )
                _LOG.warning(self.last_error)
                return False
        return self._sapi_speak(text)

    def _sapi_has_persian_voice(self) -> bool:
        try:
            voices = self._sapi.voices()
        except Exception:  # pragma: no cover - defensive
            return True
        if not voices:
            return True  # unknown: let SAPI try rather than refusing
        for voice in voices:
            marker = f"{voice.language} {voice.name}".lower()
            if "persian" in marker or "fa-ir" in marker or "farsi" in marker:
                return True
        return False

    def _piper_speak(self, text: str, voice_override: str | None = None) -> bool:
        piper = self._piper() if voice_override is None else self._piper(voice_override=voice_override)
        if piper is None:
            if not self.last_error:
                self.last_error = "Piper engine or a selected voice could not be found."
            return False
        ok = piper.speak(text)
        self.last_error = piper.last_error if not ok else ""
        if not ok:
            _LOG.error("Selected Piper voice failed: %s", self.last_error)
        return ok

    def _sapi_speak(self, text: str, voice_override: str = "") -> bool:
        with self._lock:
            voice = voice_override or self.settings.get_str("tts.sapi_voice")
            rate = self.settings.get_int("tts.rate", 0)
            volume = self.settings.get_int("tts.volume", 100)
        if not self._sapi.start():
            self.last_error = self._sapi.last_error or "The Windows speech worker could not start."
            return False
        if voice and not self._sapi.set_voice(voice):
            self.last_error = self._sapi.last_error or f"Could not select Windows voice: {voice}"
            return False
        self._sapi.set_rate(rate)
        self._sapi.set_volume(volume)
        ok = self._sapi.speak(text)
        self.last_error = self._sapi.last_error if not ok else ""
        return ok

    def _piper(self, voice_override: str | None = None) -> PiperEngine | None:
        exe = discovery.find_piper_executable(self.settings)
        if exe is None:
            self._piper_engine = None
            self._piper_signature = None
            self.last_error = "Piper executable was not found in Friday's asset folders."
            return None
        voices = self.piper_voices()
        if not voices:
            self._piper_engine = None
            self._piper_signature = None
            self.last_error = "No Piper .onnx voice was found in the Assets\\tts folder."
            return None
        selected = (
            self.settings.get_str("tts.piper_voice").strip()
            if voice_override is None
            else voice_override.strip()
        )
        if selected:
            if selected not in voices:
                self._piper_engine = None
                self._piper_signature = None
                self.last_error = f"The selected Piper voice '{selected}' is not installed."
                return None
            stem = selected
        else:
            stem = sorted(voices)[0]
        onnx, config = voices[stem]
        config_path = config or onnx.with_suffix(onnx.suffix + ".json")
        signature = (str(exe.resolve()), str(onnx.resolve()), str(config_path.resolve()))
        if signature != self._piper_signature:
            self._piper_engine = PiperEngine(exe, onnx, config_path)
            self._piper_signature = signature
        self.last_error = ""
        return self._piper_engine

    @property
    def speaking(self) -> bool:
        piper_speaking = bool(self._piper_engine and self._piper_engine.speaking)
        return self._sapi.speaking or piper_speaking

    def stop(self) -> None:
        self._sapi.stop()
        if self._piper_engine is not None:
            self._piper_engine.stop()

    def test_voice(self, voice_id: str = "") -> bool:
        if voice_id.startswith("piper:"):
            selected = voice_id.split(":", 1)[1]
            piper = self._piper(voice_override=selected)
            if piper is None:
                return False
            sample = (
                "سلام، من فرایدی هستم. صدای فارسی امیر آماده است."
                if _guess_language(selected) == "Persian"
                else "Hello. This is Friday, checking that the voice is working."
            )
            ok = piper.speak(sample)
            self.last_error = piper.last_error if not ok else ""
            return ok
        return self._sapi_speak(
            "Hello. This is Friday, checking that the voice is working.",
            voice_override=voice_id,
        )

    def shutdown(self) -> None:
        self.stop()
        self._sapi.shutdown()


def _contains_persian_script(text: str) -> bool:
    """Return True when text contains Persian/Arabic-script characters."""
    return bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]", text or ""))


def _guess_language(stem: str) -> str:
    lowered = stem.lower()
    if lowered.startswith("fa"):
        return "Persian"
    if lowered.startswith("en"):
        return "English"
    return ""
