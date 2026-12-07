"""Display brightness for the internal panel.

Windows exposes laptop panel brightness through WMI
(``WmiMonitorBrightness`` / ``WmiMonitorBrightnessMethods``). External monitors
usually do not support this, and Friday says so instead of pretending.
"""
from __future__ import annotations

import re

from . import ps
from .base import ActionResult

_NUMBER_RE = re.compile(r'"?CurrentBrightness"?\s*:\s*(\d+)')


def get_brightness() -> int | None:
    result = ps.run_ps(ps.SCRIPT_BRIGHTNESS_GET, timeout=15)
    if not result.ok:
        return None
    match = _NUMBER_RE.search(result.stdout or "")
    if not match:
        return None
    try:
        return max(0, min(100, int(match.group(1))))
    except ValueError:
        return None


def set_brightness(percent: int) -> tuple[int | None, str]:
    """Set the panel brightness. Returns (readback value, error text)."""
    target = max(0, min(100, int(percent)))
    result = ps.run_ps(ps.script_brightness_set(target), timeout=20)
    if not result.ok:
        detail = (result.error or result.stderr or "").strip()
        return None, detail or "WMI brightness control failed."
    if "OK" not in (result.stdout or ""):
        return None, (result.stdout or "").strip() or "WMI did not confirm the change."
    readback = get_brightness()
    if readback is None:
        # The write succeeded but the readback path failed: report the write.
        return target, ""
    if abs(readback - target) > 2:
        return readback, f"Windows reports {readback}% after asking for {target}%."
    return readback, ""


def action_set(percent: int) -> ActionResult:
    readback, error = set_brightness(percent)
    if readback is None:
        return ActionResult.failure(
            "brightness_unsupported",
            detail=f"Brightness control unavailable: {error}",
            error=error,
        )
    if error:
        return ActionResult.failure("brightness_unsupported", detail=error, error=error)
    return ActionResult.success("brightness_set", detail=f"Brightness {readback}%.", percent=readback)


def action_adjust(delta: int) -> ActionResult:
    current = get_brightness()
    if current is None:
        return ActionResult.failure(
            "brightness_unsupported", detail="Current brightness could not be read."
        )
    target = max(0, min(100, current + int(delta)))
    return action_set(target)


def action_get() -> ActionResult:
    current = get_brightness()
    if current is None:
        return ActionResult.failure(
            "brightness_unsupported", detail="Brightness is unavailable on this display."
        )
    return ActionResult.success("brightness_set", detail=f"Brightness {current}%.", percent=current)
