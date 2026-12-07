"""Camera, microphone and location: what Windows actually permits.

Windows does not offer a supported way for a desktop application to switch an
individual camera device off; what it does expose is the per-user privacy
switch. Friday reads that switch (read-only), reports it honestly and opens the
matching settings page so the user stays in control.
"""
from __future__ import annotations

from .base import ActionResult
from .web import SETTINGS_PAGES, open_settings

DEVICE_KEYS = {
    "camera": ("webcam", "camera"),
    "microphone": ("microphone", "microphone"),
    "location": ("location", "location"),
}

_CONSENT_ROOT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


def consent_state(kind: str) -> str:
    """Read the Windows privacy switch: Allow / Deny / PromptOnQuery / unknown."""
    if kind not in DEVICE_KEYS:
        return "unknown"
    key_name, _label = DEVICE_KEYS[kind]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{_CONSENT_ROOT}\\{key_name}") as key:
            value, _type = winreg.QueryValueEx(key, "Value")
            text = str(value).strip()
            return text or "unknown"
    except (ImportError, FileNotFoundError, OSError):
        return "unknown"


def device_info(kind: str) -> ActionResult:
    if kind not in DEVICE_KEYS:
        raise ValueError(f"Unknown device kind: {kind}")
    _key, label = DEVICE_KEYS[kind]
    state = consent_state(kind)
    opened = open_settings(kind)
    detail = f"Windows {label} privacy setting: {state}."
    if not opened:
        return ActionResult.failure(
            "settings_unavailable",
            detail=detail + " The settings page could not be opened.",
            page=label,
        )
    return ActionResult(
        ok=True,
        speech_key="settings_opened",
        detail=detail + " Opened the privacy settings page (individual apps still need their own permission).",
        speech_fields={"page": label},
        data={"state": state, "settings": SETTINGS_PAGES[kind][0]},
    )
