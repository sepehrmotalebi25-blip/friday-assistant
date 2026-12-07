"""Persistent application settings.

Stored as JSON in ``%APPDATA%\\Friday\\settings.json`` and written atomically.
Unknown keys are preserved, so opening a settings file written by a newer
build never silently throws information away.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

from . import paths

DEFAULTS: dict[str, Any] = {
    "app": {
        "start_with_windows": False,
        "minimize_to_tray": True,
        "start_minimised": False,
        "first_run": True,
        "compact_window": False,
    },
    "assistant": {
        # Language used for typed chat replies. Voice recognition is always English.
        "reply_language": "auto",
    },
    "speech": {
        # The microphone recognizer is intentionally English-only.
        "input_language": "en",
        "language": "en",  # legacy key; retained as English for older builds
        "stt_model_id": "small.en",
        "stt_model_path": "",
        "compute_type": "int8",
        "cpu_threads": 0,
        "microphone": "",
        "ptt_hotkey": "ctrl+alt+space",
        "ptt_global": True,
        "silence_timeout_ms": 1400,
        "silence_threshold": 0.012,
        "max_utterance_seconds": 25,
        "warm_up_on_start": True,
    },
    "wake": {
        "enabled": False,
        "engine": "openwakeword",
        "model": "",
        "threshold": 0.55,
        "chunk_ms": 80,
    },
    "tts": {
        "engine": "sapi",
        "sapi_voice": "",
        "rate": 0,
        "volume": 100,
        "piper_voice": "",
        "piper_executable": "",
        "speak_replies": True,
        "speak_alerts": True,
        "speak_on_startup": True,
    },
    "ai": {
        "provider": "local",
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "",
        "cloud_endpoint": "https://api.openai.com/v1",
        "cloud_model": "gpt-4o-mini",
        "cloud_consent": False,
        "temperature": 0.7,
        "max_tokens": 400,
        "history_turns": 8,
    },
    "monitor": {
        "interval_ms": 2000,
        "gpu_interval_ms": 3000,
        "alerts_enabled": True,
        "battery_low": 20,
        "battery_critical": 10,
        "cpu_high": 90,
        "ram_high": 90,
        "sustained_seconds": 60,
        "disk_low_percent": 10,
        "alert_cooldown_seconds": 900,
        "check_internet": True,
    },
    "paths": {
        "assets_dir": "",
        "screenshot_dir": "",
        "custom_model_dirs": [],
        "extra_search_dev_paths": True,
    },
    "downloads": {
        "auto_install": True,
        "timeout_seconds": 60,
    },
    "ui": {
        "show_waveform": True,
        "always_on_top_compact": True,
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into ``base`` in place."""
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


class Settings:
    """Dotted-key settings store with atomic persistence."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else paths.config_file()
        self._lock = threading.RLock()
        self._data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.last_error = ""
        self.load()

    # ------------------------------------------------------------------ io
    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> None:
        with self._lock:
            data = copy.deepcopy(DEFAULTS)
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                self._data = data
                return
            except (OSError, ValueError) as exc:
                self.last_error = f"Could not read settings: {exc}"
                try:
                    self._path.replace(self._path.with_suffix(".json.broken"))
                except OSError:
                    pass
                self._data = data
                return
            if isinstance(raw, dict):
                _merge(data, raw)
            self._data = data
            self.last_error = ""

    def save(self) -> bool:
        with self._lock:
            payload = json.dumps(self._data, indent=2, ensure_ascii=False)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(payload + "\n", encoding="utf-8")
                os.replace(tmp, self._path)
                self.last_error = ""
                return True
            except OSError as exc:
                self.last_error = f"Could not save settings: {exc}"
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                return False

    # --------------------------------------------------------------- access
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._data
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return node

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    def get_int(self, key: str, default: int = 0) -> int:
        value = self.get(key, default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        value = self.get(key, default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def get_str(self, key: str, default: str = "") -> str:
        value = self.get(key, default)
        if value is None:
            return default
        return str(value)

    def get_list(self, key: str) -> list[Any]:
        value = self.get(key, [])
        return list(value) if isinstance(value, (list, tuple)) else []

    def set(self, key: str, value: Any, save: bool = False) -> None:
        with self._lock:
            parts = key.split(".")
            node = self._data
            for part in parts[:-1]:
                nxt = node.get(part)
                if not isinstance(nxt, dict):
                    nxt = {}
                    node[part] = nxt
                node = nxt
            node[parts[-1]] = value
        if save:
            self.save()

    def update(self, mapping: dict[str, Any], save: bool = True) -> None:
        for key, value in mapping.items():
            self.set(key, value)
        if save:
            self.save()

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    # ------------------------------------------------------------- helpers
    def assets_dir(self) -> Path:
        custom = paths.expand_path(self.get_str("paths.assets_dir"))
        return custom if custom is not None else paths.default_assets_dir()

    def screenshot_dir(self) -> Path:
        custom = paths.expand_path(self.get_str("paths.screenshot_dir"))
        return custom if custom is not None else paths.default_screenshot_dir()

    def custom_model_dirs(self) -> list[Path]:
        out: list[Path] = []
        for entry in self.get_list("paths.custom_model_dirs"):
            resolved = paths.expand_path(entry)
            if resolved is not None:
                out.append(resolved)
        return out

    def reset_section(self, section: str) -> None:
        default = DEFAULTS.get(section)
        if default is None:
            return
        self.set(section, copy.deepcopy(default), save=True)
