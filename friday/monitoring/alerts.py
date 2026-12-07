"""Threshold alerts: battery, sustained CPU, RAM, disk and connectivity.

Each alert kind has its own cooldown so the user is not nagged, and sustained
conditions (high CPU) must hold for a configured number of seconds before an
alert fires. Nothing is measured here: the engine only looks at a snapshot, so
it can be tested without any hardware.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

LOW = "low"
WARNING = "warning"
CRITICAL = "critical"


@dataclass(frozen=True)
class Alert:
    kind: str
    speech_key: str
    severity: str = WARNING
    fields: dict[str, Any] = field(default_factory=dict)
    detail: str = ""


class AlertEngine:
    def __init__(self, settings) -> None:
        self.settings = settings
        self._last_fired: dict[str, float] = {}
        self._above_since: dict[str, float] = {}
        self._previous: dict[str, Any] = {}

    # ------------------------------------------------------------------ util
    def _threshold(self, key: str, default: float) -> float:
        try:
            return float(self.settings.get(f"monitor.{key}", default))
        except (TypeError, ValueError):
            return default

    def _cooldown_ok(self, kind: str, now: float) -> bool:
        cooldown = self._threshold("alert_cooldown_seconds", 900)
        last = self._last_fired.get(kind)
        return last is None or (now - last) >= cooldown

    def _fire(self, alerts: list[Alert], alert: Alert, now: float) -> None:
        if not self._cooldown_ok(alert.kind, now):
            return
        self._last_fired[alert.kind] = now
        alerts.append(alert)

    def reset(self) -> None:
        self._last_fired.clear()
        self._above_since.clear()
        self._previous.clear()

    # -------------------------------------------------------------- evaluate
    def evaluate(self, snapshot: dict[str, Any], now: float | None = None) -> list[Alert]:
        now = time.time() if now is None else now
        alerts: list[Alert] = []
        if not getattr(self.settings, "get_bool", None) or not self.settings.get_bool(
            "monitor.alerts_enabled", True
        ):
            return alerts

        self._battery(snapshot, alerts, now)
        self._sustained(snapshot, alerts, now, "cpu")
        self._ram(snapshot, alerts, now)
        self._disk(snapshot, alerts, now)
        self._internet(snapshot, alerts, now)
        self._temperature(snapshot, alerts, now)
        return alerts

    def _battery(self, snapshot: dict[str, Any], alerts: list[Alert], now: float) -> None:
        percent = snapshot.get("battery_percent")
        charging = bool(snapshot.get("battery_charging"))
        previous = self._previous.get("battery_charging")
        if isinstance(percent, int):
            low = self._threshold("battery_low", 20)
            critical = self._threshold("battery_critical", 10)
            if percent <= critical and not charging:
                self._fire(
                    alerts,
                    Alert(
                        "battery_critical",
                        "alert_critical_battery",
                        CRITICAL,
                        {"percent": percent},
                        f"Battery critical at {percent}%.",
                    ),
                    now,
                )
            elif percent <= low and not charging:
                self._fire(
                    alerts,
                    Alert(
                        "battery_low",
                        "alert_low_battery",
                        WARNING,
                        {"percent": percent},
                        f"Battery low at {percent}%.",
                    ),
                    now,
                )
            if previous is False and charging and percent < 100:
                self._fire(
                    alerts,
                    Alert("battery_charging", "alert_charging", LOW, {"percent": percent}, "Charger connected."),
                    now,
                )
        self._previous["battery_charging"] = charging

    def _sustained(
        self,
        snapshot: dict[str, Any],
        alerts: list[Alert],
        now: float,
        metric: str,
    ) -> None:
        value = snapshot.get(f"{metric}_percent")
        if not isinstance(value, (int, float)):
            return
        threshold = self._threshold(f"{metric}_high", 90)
        key = f"{metric}_high"
        if value >= threshold:
            since = self._above_since.setdefault(key, now)
            hold = self._threshold("sustained_seconds", 60)
            if now - since >= hold:
                speech_key = "alert_high_cpu" if metric == "cpu" else "alert_high_ram"
                self._fire(
                    alerts,
                    Alert(
                        key,
                        speech_key,
                        WARNING,
                        {"percent": int(round(value))},
                        f"{metric.upper()} has been above {threshold:.0f}% for {int(now - since)}s.",
                    ),
                    now,
                )
        else:
            self._above_since.pop(key, None)

    def _ram(self, snapshot: dict[str, Any], alerts: list[Alert], now: float) -> None:
        # RAM alerts fire as soon as the threshold is crossed.
        value = snapshot.get("ram_percent")
        if not isinstance(value, (int, float)):
            return
        threshold = self._threshold("ram_high", 90)
        if value >= threshold:
            self._fire(
                alerts,
                Alert(
                    "ram_high",
                    "alert_high_ram",
                    WARNING,
                    {"percent": int(round(value))},
                    f"RAM at {value:.0f}%.",
                ),
                now,
            )

    def _disk(self, snapshot: dict[str, Any], alerts: list[Alert], now: float) -> None:
        value = snapshot.get("disk_percent_free")
        if not isinstance(value, (int, float)):
            return
        threshold = self._threshold("disk_low_percent", 10)
        if value <= threshold:
            self._fire(
                alerts,
                Alert(
                    "disk_low",
                    "alert_low_disk",
                    WARNING,
                    {"percent": int(round(value)), "drive": snapshot.get("disk_drive", "C:")},
                    f"Only {value:.1f}% free on {snapshot.get('disk_drive', 'C:')}.",
                ),
                now,
            )

    def _internet(self, snapshot: dict[str, Any], alerts: list[Alert], now: float) -> None:
        online = snapshot.get("internet")
        if online is None:
            return
        previous = self._previous.get("internet")
        self._previous["internet"] = online
        if online is False and previous is not False:
            self._fire(
                alerts,
                Alert("offline", "alert_offline", WARNING, {}, "Internet connection lost."),
                now,
            )
        elif online is True and previous is False:
            self._fire(
                alerts,
                Alert("online", "alert_online", LOW, {}, "Internet connection restored."),
                now,
            )

    def _temperature(self, snapshot: dict[str, Any], alerts: list[Alert], now: float) -> None:
        value = snapshot.get("temperature_c")
        if not isinstance(value, (int, float)):
            return  # Friday never invents a temperature reading.
        limit = self._threshold("temperature_high", 90)
        if value >= limit:
            self._fire(
                alerts,
                Alert(
                    "temperature_high",
                    "alert_high_cpu",
                    CRITICAL,
                    {"percent": int(round(value))},
                    f"Reported temperature {value:.0f}C.",
                ),
                now,
            )
