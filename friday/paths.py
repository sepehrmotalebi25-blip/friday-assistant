"""Filesystem locations used by Friday.

Every path is derived at runtime from the operating system, so nothing in the
released application depends on the developer's personal folders. Optional
development-time search locations live in :mod:`friday.discovery` and are only
used when they happen to exist.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Friday"


def is_frozen() -> bool:
    """True when running from a PyInstaller build."""
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """Folder the application was started from (exe folder when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """Read-only files shipped with the application."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", install_dir()))
    return Path(__file__).resolve().parent


def _from_env(name: str, fallback: Path) -> Path:
    raw = os.environ.get(name)
    return Path(raw) if raw else fallback


def roaming_dir() -> Path:
    """Per-user configuration (settings, personality, credentials)."""
    base = _from_env("APPDATA", Path.home() / "AppData" / "Roaming")
    return base / APP_NAME


def local_dir() -> Path:
    """Per-user machine-local data (logs, downloaded assets)."""
    base = _from_env("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    return base / APP_NAME


def config_file() -> Path:
    return roaming_dir() / "settings.json"


def personality_file() -> Path:
    return roaming_dir() / "personality.json"


def credentials_file() -> Path:
    return roaming_dir() / "credentials.dat"


def log_dir() -> Path:
    return local_dir() / "Logs"


def default_assets_dir() -> Path:
    return local_dir() / "Assets"


def stt_dir() -> Path:
    return default_assets_dir() / "stt"


def wakeword_dir() -> Path:
    return default_assets_dir() / "wakeword"


def tts_dir() -> Path:
    return default_assets_dir() / "tts"


def engines_dir() -> Path:
    return default_assets_dir() / "engines"


def downloads_dir() -> Path:
    return default_assets_dir() / "_downloads"


def pictures_dir() -> Path:
    """The user's Pictures known folder, falling back to the home directory."""
    candidates = [
        Path.home() / "Pictures",
        _from_env("USERPROFILE", Path.home()) / "Pictures",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return Path.home()


def default_screenshot_dir() -> Path:
    return pictures_dir() / APP_NAME


def expand_path(value: str | os.PathLike[str] | None) -> Path | None:
    """Expand %VARS% and ~ in a user supplied path. Empty values give None."""
    if value is None:
        return None
    text = str(value).strip().strip('"')
    if not text:
        return None
    return Path(os.path.expandvars(os.path.expanduser(text)))


def ensure_dir(path: Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_roaming() -> Path:
    return ensure_dir(roaming_dir())


def startup_dir() -> Path:
    """Start Menu ``Startup`` folder for the current user."""
    base = _from_env("APPDATA", Path.home() / "AppData" / "Roaming")
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
