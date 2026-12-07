"""Start Friday with Windows (per-user Run entry).

This writes only Friday's own value under ``HKCU`` - no policies, no
machine-wide keys, no other software's settings are touched.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import paths

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Friday"


def launch_command() -> str:
    """Command line Windows should run at sign-in."""
    if paths.is_frozen():
        return f'"{Path(sys.executable)}"'
    entry = paths.install_dir() / "main.py"
    return f'"{Path(sys.executable)}" "{entry}"'


def is_enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _type = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except (ImportError, FileNotFoundError, OSError):
        return False


def set_enabled(enabled: bool) -> tuple[bool, str]:
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
    except (ImportError, OSError) as exc:
        return False, f"Could not update the Windows startup entry: {exc}"
    actual = is_enabled()
    if actual != enabled:
        return False, "The Windows startup entry did not change."
    return True, "Start with Windows " + ("enabled." if enabled else "disabled.")
