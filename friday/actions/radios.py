"""Wi-Fi and Bluetooth radio control with state verification.

Wi-Fi adapters are toggled with ``netsh`` (which needs an elevated prompt on
most systems); Bluetooth radios are toggled through their Plug-and-Play device.
Both paths re-read the real state afterwards and report exactly what happened,
including "Windows refused" and "an administrator is required".
"""
from __future__ import annotations

import json
import re

from . import ps
from .base import ActionResult, ActionRejected

ADAPTER_NAME_RE = re.compile(r"^[A-Za-z0-9 ._()#-]{1,64}$")
INSTANCE_ID_RE = re.compile(r"^[A-Za-z0-9\\_\-&.{}\[\]]{1,200}$")


# ------------------------------------------------------- WinRT software radios
def _winrt_state(kind: str) -> str | None:
    """'On' / 'Off' / 'Disabled' for the radio, or None when WinRT is unavailable."""
    result = ps.run_ps(ps.script_radio_state(kind), timeout=25)
    if not result.ok:
        return None
    data = result.json()
    if isinstance(data, dict):
        state = str(data.get("State") or "").strip()
        return state or None
    return None


def _winrt_set(kind: str, enabled: bool) -> tuple[bool, str]:
    """Try the admin-free WinRT path. Returns (verified_success, detail)."""
    result = ps.run_ps(ps.script_radio_set(kind, enabled), timeout=30)
    detail = (result.stdout or result.error or "").strip()
    if not result.ok or "NORADIO" in detail:
        return False, detail
    if "Allowed" not in detail:
        return False, f"Windows answered: {detail or 'no reply'}"
    state = _winrt_state(kind)
    wanted = "On" if enabled else "Off"
    return state == wanted, f"radio state is {state}"


# ------------------------------------------------------------------- Wi-Fi
def wifi_adapter() -> dict | None:
    result = ps.run_ps(ps.SCRIPT_WIFI_ADAPTER, timeout=20)
    if not result.ok:
        return None
    data = result.json()
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return None
    name = str(data.get("Name") or "").strip()
    if not name:
        return None
    return {
        "name": name,
        "status": str(data.get("Status") or "Unknown"),
        "description": str(data.get("InterfaceDescription") or ""),
    }


def wifi_state() -> dict | None:
    adapter = wifi_adapter()
    if adapter is None:
        return None
    enabled = adapter["status"].lower() not in {"disabled", "not present"}
    if enabled and _winrt_state("wifi") == "Off":
        enabled = False  # radio switched off in software (Airplane-mode style)
    detail = None
    result = ps.run_command(["netsh", "wlan", "show", "interfaces"], timeout=20)
    if result.ok:
        match = re.search(r"^\s*State\s*:\s*(\S+)", result.stdout or "", re.MULTILINE)
        if match:
            detail = match.group(1)
    return {"enabled": enabled, "status": adapter["status"], "connection": detail, "name": adapter["name"]}


def set_wifi(enabled: bool) -> ActionResult:
    ok, detail = _winrt_set("wifi", enabled)
    if ok:
        key = "wifi_on" if enabled else "wifi_off"
        return ActionResult.success(key, detail=f"Wi-Fi radio {'on' if enabled else 'off'} (verified, {detail}).")
    adapter = wifi_adapter()
    if adapter is None:
        return ActionResult.failure(
            "radio_failed", detail="No wireless adapter was found on this machine."
        )
    name = adapter["name"]
    if not ADAPTER_NAME_RE.match(name):
        raise ActionRejected("Unexpected wireless adapter name.")

    if adapter["status"].lower() == ("disabled" if not enabled else "up") and enabled:
        return ActionResult.success("wifi_on", detail=f"Wi-Fi adapter {name} is already up.")
    if not enabled and adapter["status"].lower() == "disabled":
        return ActionResult.success("wifi_off", detail=f"Wi-Fi adapter {name} is already disabled.")

    mode = "enabled" if enabled else "disabled"
    result = ps.run_command(
        ["netsh", "interface", "set", "interface", f'name={name}', f"admin={mode}"], timeout=30
    )
    state = wifi_state()
    if state is None:
        return ActionResult.failure(
            "radio_failed",
            detail=(result.error or "The adapter state could not be read back.").strip(),
        )
    if state["enabled"] == enabled:
        key = "wifi_on" if enabled else "wifi_off"
        return ActionResult.success(key, detail=f"Wi-Fi {mode} (verified).", data=state)

    detail = (result.error or result.stdout or "").strip()
    needs_admin = "elevat" in detail.lower() or "access is denied" in detail.lower() or result.code != 0
    if needs_admin:
        return ActionResult(
            ok=False,
            speech_key="wifi_needs_admin",
            detail=f"Windows refused the change: {detail or 'administrator rights required'}",
            needs_admin=True,
            data=state,
        )
    return ActionResult.failure("radio_failed", detail=f"Wi-Fi is still {state['status']}.", data=state)


# -------------------------------------------------------------- Bluetooth
def bluetooth_radio() -> dict | None:
    result = ps.run_ps(ps.SCRIPT_BLUETOOTH_RADIO, timeout=20)
    if not result.ok:
        return None
    data = result.json()
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return None
    instance = str(data.get("InstanceId") or "").strip()
    if not instance:
        return None
    return {
        "name": str(data.get("FriendlyName") or "Bluetooth"),
        "status": str(data.get("Status") or "Unknown"),
        "instance_id": instance,
    }


def bluetooth_state() -> dict | None:
    radio = bluetooth_radio()
    soft = _winrt_state("bluetooth")
    if radio is None:
        if soft is None:
            return None
        return {"enabled": soft == "On", "status": soft, "name": "Bluetooth"}
    enabled = radio["status"].lower() in {"ok", "unknown", "degraded"}
    if soft is not None:
        enabled = enabled and soft == "On"
    return {"enabled": enabled, "status": radio["status"], "name": radio["name"]}


def set_bluetooth(enabled: bool) -> ActionResult:
    ok, detail = _winrt_set("bluetooth", enabled)
    if ok:
        key = "bluetooth_on" if enabled else "bluetooth_off"
        return ActionResult.success(
            key, detail=f"Bluetooth {'on' if enabled else 'off'} (verified, {detail})."
        )
    radio = bluetooth_radio()
    if radio is None:
        return ActionResult.failure(
            "radio_failed", detail="No Bluetooth radio was found on this machine."
        )
    instance = radio["instance_id"]
    if not INSTANCE_ID_RE.match(instance):
        raise ActionRejected("Unexpected Bluetooth device identifier.")

    current = bluetooth_state()
    if current and current["enabled"] == enabled:
        key = "bluetooth_on" if enabled else "bluetooth_off"
        return ActionResult.success(key, detail=f"Bluetooth already {'on' if enabled else 'off'}.", data=current)

    try:
        script = ps.script_pnp_set(instance, enabled)
    except ValueError as exc:
        raise ActionRejected(str(exc)) from None
    result = ps.run_ps(script, timeout=45)
    state = bluetooth_state()
    if state is not None and state["enabled"] == enabled:
        key = "bluetooth_on" if enabled else "bluetooth_off"
        return ActionResult.success(key, detail=f"Bluetooth {'enabled' if enabled else 'disabled'} (verified).", data=state)

    detail = (result.error or result.stderr or "").strip()
    needs_admin = (
        "access is denied" in detail.lower()
        or "requires elevation" in detail.lower()
        or "not have sufficient" in detail.lower()
        or "privilege" in detail.lower()
    )
    if needs_admin:
        return ActionResult(
            ok=False,
            speech_key="bluetooth_needs_admin",
            detail=f"Administrator rights required: {detail}",
            needs_admin=True,
            data=state or {},
        )
    return ActionResult.failure(
        "radio_failed",
        detail=f"Bluetooth is still {state['status'] if state else 'unknown'}. {detail}".strip(),
        data=state or {},
    )


def parse_json(text: str) -> object | None:  # pragma: no cover - helper for tests
    try:
        return json.loads(text)
    except ValueError:
        return None
