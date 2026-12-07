"""Compact telemetry rails matching the classic F.R.I.D.A.Y. HUD."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from . import theme


def _percent(value) -> int | None:
    if isinstance(value, (int, float)):
        return max(0, min(100, int(round(value))))
    return None


class MetricCard(QFrame):
    """One narrow telemetry row with a value and a fine signal bar."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricRow")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self._title = QLabel(title.upper())
        self._title.setObjectName("MetricTitle")
        self._value = QLabel("--")
        self._value.setObjectName("MetricValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self._title, 1)
        top.addWidget(self._value)
        self._sub = QLabel("")
        self._sub.setObjectName("MetricSub")
        self._sub.setMaximumHeight(15)
        self._sub.setWordWrap(False)
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(3)
        layout.addLayout(top)
        layout.addWidget(self._sub)
        layout.addWidget(self._bar)

    def set_value(self, value: str, percent: int | None, sub: str = "", warn: bool = False) -> None:
        self._value.setText(value)
        self._sub.setText(sub)
        self._bar.setVisible(percent is not None)
        if percent is not None:
            self._bar.setValue(percent)
        colour = theme.DANGER if warn or (percent is not None and percent >= 90) else (
            theme.WARN if percent is not None and percent >= 75 else theme.ACCENT
        )
        self._value.setStyleSheet(f"color: {colour};")


class HudPanel(QWidget):
    """Single-column SYSTEM panel: CPU, memory, mic, network, brain and ears."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.cpu = MetricCard("CPU")
        self.ram = MetricCard("MEMORY")
        self.gpu = MetricCard("GPU")
        self.battery = MetricCard("BATTERY")
        self.mic = MetricCard("MIC")
        self.wifi = MetricCard("NETWORK")
        self.brain = MetricCard("BRAIN")
        self.ears = MetricCard("EARS")
        for row in (self.cpu, self.ram, self.mic, self.wifi, self.brain, self.ears, self.gpu, self.battery):
            layout.addWidget(row)
        layout.addStretch(1)

    def update_snapshot(self, data: dict) -> None:
        cpu = _percent(data.get("cpu_percent"))
        self.cpu.set_value(f"{cpu}%" if cpu is not None else "--", cpu)

        ram = _percent(data.get("ram_percent"))
        ram_sub = ""
        if data.get("ram_used_gb") is not None and data.get("ram_total_gb") is not None:
            ram_sub = f"{data['ram_used_gb']} / {data['ram_total_gb']} GB"
        self.ram.set_value(f"{ram}%" if ram is not None else "--", ram, ram_sub)

        gpu = _percent(data.get("gpu_percent"))
        gpu_name = str(data.get("gpu_name") or "")
        if len(gpu_name) > 27:
            gpu_name = gpu_name[:25] + "…"
        self.gpu.set_value(f"{gpu}%" if gpu is not None else "N/A", gpu, gpu_name)

        percent = data.get("battery_percent")
        charging = bool(data.get("battery_charging"))
        if isinstance(percent, int):
            self.battery.set_value(f"{percent}%", percent, "CHARGING" if charging else "ON BATTERY", warn=percent <= 15 and not charging)
        else:
            self.battery.set_value("N/A", None, "NO BATTERY")

        internet = data.get("internet")
        network_text = "ONLINE" if internet is True else "OFFLINE" if internet is False else "--"
        self.wifi.set_value(network_text, None, "INTERNET PROBE")

    def set_mic(self, level: float) -> None:
        pct = _percent(max(0.0, min(1.0, float(level))) * 100)
        self.mic.set_value(f"{pct}%", pct, "INPUT LEVEL")

    def set_aux(self, brain: str = "--", ears: str = "ENGLISH") -> None:
        self.brain.set_value(brain or "--", None, "LOCAL MODEL")
        self.ears.set_value(ears or "ENGLISH", None, "VOICE INPUT")
