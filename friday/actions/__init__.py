"""The complete, explicit list of things Friday may do.

Handlers receive only validated parameters. Adding a capability means adding a
:class:`~friday.actions.base.ActionSpec` here, which is also what the Privacy
settings tab displays.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from . import apps, brightness, devices, radios, screenshot, volume, web
from .base import (
    ActionRegistry,
    ActionRequest,
    ActionResult,
    ActionRejected,
    ActionSpec,
    Param,
)

__all__ = [
    "ActionRegistry",
    "ActionRequest",
    "ActionResult",
    "ActionRejected",
    "ActionSpec",
    "Param",
    "ActionContext",
    "build_registry",
    "describe_actions",
]

SettingsLike = Any


@dataclass
class ActionContext:
    """Everything a handler needs, injected once."""

    settings: SettingsLike
    snapshot_provider: Callable[[], dict[str, Any]] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _system_report(ctx: ActionContext) -> ActionResult:
    if ctx.snapshot_provider is None:
        return ActionResult.failure("unsupported", detail="System monitoring is not running.")
    snapshot = ctx.snapshot_provider() or {}
    cpu = snapshot.get("cpu_percent")
    ram = snapshot.get("ram_percent")
    gpu = snapshot.get("gpu_percent")
    gpu_name = snapshot.get("gpu_name") or ""
    gpu_text = f"{gpu}%" if isinstance(gpu, (int, float)) else "unavailable"
    if isinstance(gpu, (int, float)) and gpu_name:
        gpu_text = f"{gpu_text} ({gpu_name})"

    def _fmt(value: Any) -> str:
        return f"{round(value)}" if isinstance(value, (int, float)) else "?"

    detail = (
        f"CPU {_fmt(cpu)}%, RAM {_fmt(ram)}% "
        f"({snapshot.get('ram_used_gb', '?')}/{snapshot.get('ram_total_gb', '?')} GB), "
        f"GPU {gpu_text}."
    )
    return ActionResult(
        ok=True,
        speech_key="system_report",
        detail=detail,
        speech_fields={"cpu": _fmt(cpu), "ram": _fmt(ram), "gpu": gpu_text},
        data=snapshot,
    )


def _battery_report(ctx: ActionContext) -> ActionResult:
    if ctx.snapshot_provider is None:
        return ActionResult.failure("unsupported", detail="System monitoring is not running.")
    snapshot = ctx.snapshot_provider() or {}
    percent = snapshot.get("battery_percent")
    charging = bool(snapshot.get("battery_charging"))
    if not isinstance(percent, int):
        return ActionResult.failure(
            "battery_unknown", detail="No battery reported by this machine."
        )
    return ActionResult(
        ok=True,
        speech_key="battery_report",
        detail=f"Battery {percent}%" + (" (charging)" if charging else ""),
        speech_fields={"percent": percent, "charging": ""},
        data={"percent": percent, "charging": charging},
    )


def build_registry(ctx: ActionContext) -> ActionRegistry:
    registry = ActionRegistry()

    registry.register(
        ActionSpec(
            "app.launch",
            "Open an installed application",
            lambda p: apps.launch(p["app"]),
            {"app": Param("text", max_length=80)},
            category="applications",
        )
    )
    registry.register(
        ActionSpec(
            "app.close",
            "Close a running application gracefully",
            lambda p: apps.close(p["app"], force=bool(p.get("force"))),
            {"app": Param("text", max_length=80), "force": Param("bool", required=False, default=False)},
            category="applications",
            sensitive=True,
        )
    )
    registry.register(
        ActionSpec(
            "app.status",
            "Check whether an application is running",
            lambda p: apps.status(p["app"]),
            {"app": Param("text", max_length=80)},
            category="applications",
        )
    )

    registry.register(
        ActionSpec(
            "volume.get",
            "Read the current volume",
            lambda _p: volume.action_get(),
            {},
            category="audio",
        )
    )
    registry.register(
        ActionSpec(
            "volume.set",
            "Set the volume to a percentage",
            lambda p: volume.action_set(p["percent"]),
            {"percent": Param("int", minimum=0, maximum=100)},
            category="audio",
        )
    )
    registry.register(
        ActionSpec(
            "volume.adjust",
            "Raise or lower the volume by a number of percent",
            lambda p: volume.action_adjust(p["delta"]),
            {"delta": Param("int", minimum=-100, maximum=100)},
            category="audio",
        )
    )
    registry.register(
        ActionSpec(
            "volume.mute",
            "Mute or unmute the output",
            lambda p: volume.action_mute(bool(p["muted"])),
            {"muted": Param("bool")},
            category="audio",
        )
    )

    registry.register(
        ActionSpec(
            "brightness.get",
            "Read the display brightness",
            lambda _p: brightness.action_get(),
            {},
            category="display",
        )
    )
    registry.register(
        ActionSpec(
            "brightness.set",
            "Set the display brightness to a percentage",
            lambda p: brightness.action_set(p["percent"]),
            {"percent": Param("int", minimum=0, maximum=100)},
            category="display",
        )
    )
    registry.register(
        ActionSpec(
            "brightness.adjust",
            "Raise or lower the display brightness",
            lambda p: brightness.action_adjust(p["delta"]),
            {"delta": Param("int", minimum=-100, maximum=100)},
            category="display",
        )
    )

    registry.register(
        ActionSpec(
            "wifi.status",
            "Check whether Wi-Fi is enabled and connected",
            lambda _p: _radio_status("wifi"),
            {},
            category="network",
        )
    )
    registry.register(
        ActionSpec(
            "wifi.set",
            "Enable or disable the Wi-Fi adapter",
            lambda p: radios.set_wifi(bool(p["enabled"])),
            {"enabled": Param("bool")},
            category="network",
            sensitive=True,
        )
    )
    registry.register(
        ActionSpec(
            "bluetooth.status",
            "Check whether the Bluetooth radio is enabled",
            lambda _p: _radio_status("bluetooth"),
            {},
            category="network",
        )
    )
    registry.register(
        ActionSpec(
            "bluetooth.set",
            "Enable or disable the Bluetooth radio",
            lambda p: radios.set_bluetooth(bool(p["enabled"])),
            {"enabled": Param("bool")},
            category="network",
            sensitive=True,
        )
    )

    registry.register(
        ActionSpec(
            "screenshot.capture",
            "Capture the screen into the screenshot folder",
            lambda _p: screenshot.action_capture(ctx.settings.screenshot_dir()),
            {},
            category="screen",
        )
    )
    registry.register(
        ActionSpec(
            "web.search",
            "Open a Google search for the given text",
            lambda p: web.action_search(p["query"]),
            {"query": Param("text", max_length=web.MAX_QUERY)},
            category="web",
        )
    )
    registry.register(
        ActionSpec(
            "settings.open",
            "Open an approved Windows settings page",
            lambda p: web.action_settings(p["page"]),
            {"page": Param("choice", choices=tuple(sorted(web.SETTINGS_PAGES)))},
            category="settings",
        )
    )
    registry.register(
        ActionSpec(
            "device.info",
            "Report a device privacy setting and open its settings page",
            lambda p: devices.device_info(p["device"]),
            {"device": Param("choice", choices=tuple(sorted(devices.DEVICE_KEYS)))},
            category="settings",
        )
    )

    registry.register(
        ActionSpec(
            "system.report",
            "Report current CPU, RAM and GPU usage",
            lambda _p: _system_report(ctx),
            {},
            category="monitoring",
        )
    )
    registry.register(
        ActionSpec(
            "battery.report",
            "Report the battery level and charging state",
            lambda _p: _battery_report(ctx),
            {},
            category="monitoring",
        )
    )
    return registry


def _radio_status(kind: str) -> ActionResult:
    if kind == "wifi":
        state = radios.wifi_state()
        if state is None:
            return ActionResult.failure("radio_failed", detail="No wireless adapter was found.")
        key = "wifi_on" if state["enabled"] else "wifi_off"
        detail = f"Wi-Fi adapter {state['name']}: {state['status']}"
        if state.get("connection"):
            detail += f", connection {state['connection']}"
        return ActionResult(ok=state["enabled"], speech_key=key, detail=detail, data=state)

    state = radios.bluetooth_state()
    if state is None:
        return ActionResult.failure("radio_failed", detail="No Bluetooth radio was found.")
    key = "bluetooth_on" if state["enabled"] else "bluetooth_off"
    return ActionResult(
        ok=state["enabled"],
        speech_key=key,
        detail=f"Bluetooth {state['name']}: {state['status']}",
        data=state,
    )


def describe_actions(ctx: ActionContext | None = None) -> list[dict[str, Any]]:
    """The allowlist as data, for the Privacy tab and the docs."""
    if ctx is None:
        registry = build_registry(ActionContext(settings=None))
    else:
        registry = build_registry(ctx)
    return registry.describe()
