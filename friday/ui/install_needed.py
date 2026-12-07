"""Scan this PC and install whatever Friday still needs (packages, models, voices).

What was wrong before: rows were built once from a scan and never refreshed, so a started
download looked frozen; Python packages were only mentioned in a note and could not be
installed; the list order changed on every scan. Now every row is kept live by a timer,
packages install through the download manager, and "Install recommended" queues the
essentials in one click.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..downloads.catalog import COMPONENTS
from .downloads_view import ComponentRow

_ACTIVE = ("queued", "downloading", "verifying", "installing")


class _ScanResult(QObject):
    finished = Signal(object)


class InstallNeededView(QWidget):
    """Detect reusable local assets first; only offer genuinely missing items."""

    #: Shown on the first screen, in this order (catalogue order is used for the rest).
    FIRST_RUN_IDS = (
        "py.numpy",
        "py.sounddevice",
        "py.faster-whisper",
        "py.psutil",
        "stt.tiny.en",
        "stt.base.en",
        "stt.small.en",
        "tts.engine.piper",
        "tts.voice.fa_IR-amir-medium",
        "tts.voice.en_US-lessac-medium",
        "tts.voice.en_US-amy-low",
        "py.openwakeword",
        "ai.ollama",
        "ai.model.qwen2.5-3b",
        "ai.model.llama3.2-3b",
    )

    #: What "Install recommended" queues. English microphone input and optional TTS.
    RECOMMENDED_IDS = (
        "py.numpy",
        "py.sounddevice",
        "py.faster-whisper",
        "py.psutil",
        "stt.tiny.en",
        "tts.engine.piper",
        "tts.voice.fa_IR-amir-medium",
    )

    def __init__(self, manager, settings, on_message=None, on_changed=None, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.settings = settings
        self._on_message = on_message or (lambda _message: None)
        self._on_changed = on_changed or (lambda: None)
        self._rows: dict[str, ComponentRow] = {}
        self._known_installed: set[str] = set()
        self._scanned = False
        self._scanning = False
        self._scan_job = _ScanResult(self)
        self._scan_job.finished.connect(self._show_scan, Qt.ConnectionType.QueuedConnection)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        intro = QFrame()
        intro.setObjectName("Card")
        intro_layout = QVBoxLayout(intro)
        title = QLabel("Install needed")
        title.setObjectName("PageTitle")
        subtitle = QLabel(
            "Friday checks this PC first. Anything already installed is reused; only what is "
            "missing is listed. Python packages are installed with pip into the environment "
            "Friday is running in, and models are downloaded to Friday's asset folder."
        )
        subtitle.setObjectName("Hint")
        subtitle.setWordWrap(True)
        intro_layout.addWidget(title)
        intro_layout.addWidget(subtitle)
        actions = QHBoxLayout()
        self.scan_button = QPushButton("Scan this system")
        self.scan_button.setObjectName("Primary")
        self.scan_button.clicked.connect(self.scan)
        self.install_all_button = QPushButton("Install recommended")
        self.install_all_button.setToolTip(
            "Queues the missing essentials: microphone and speech packages, a compact English "
            "Whisper model, the Piper engine and the Persian voice (Amir) for spoken replies."
        )
        self.install_all_button.clicked.connect(self._install_recommended)
        self.install_all_button.setEnabled(False)
        actions.addWidget(self.scan_button)
        actions.addWidget(self.install_all_button)
        actions.addStretch(1)
        intro_layout.addLayout(actions)
        root.addWidget(intro)

        self.summary = QLabel("Scanning…")
        self.summary.setObjectName("SectionTitle")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        foot = QLabel(
            "Windows' built-in SAPI voices need no download. Friday listens to spoken English only. "
            "Typed chat may be English or Persian, and replies can be spoken with the matching "
            "installed voice. Tiny English is the lightest choice for older CPUs."
        )
        foot.setObjectName("Hint")
        foot.setWordWrap(True)
        root.addWidget(foot)

        # Keep rows alive: progress bars and buttons follow the download manager.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(700)
        QTimer.singleShot(150, self.scan)

    # ------------------------------------------------------------------ scan
    def scan(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self.scan_button.setEnabled(False)
        self.scan_button.setText("Scanning…")
        self.summary.setText("Checking installed components and searching Friday's asset folders…")

        def work() -> None:
            try:
                self.manager.invalidate()
                result = {"snapshot": self.manager.snapshot()}
            except Exception as exc:  # surfaced in the page
                result = {"error": str(exc)}
            self._scan_job.finished.emit(result)

        threading.Thread(target=work, daemon=True).start()

    def _clear(self) -> None:
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._rows.clear()

    def _ordered(self, snapshot: dict[str, dict]) -> list[dict]:
        order = {cid: index for index, cid in enumerate(self.FIRST_RUN_IDS)}
        items = [snapshot[cid] for cid in self.FIRST_RUN_IDS if cid in snapshot]
        catalogue = {component.id: i for i, component in enumerate(COMPONENTS)}
        items.sort(key=lambda item: order.get(item["id"], catalogue.get(item["id"], 999)))
        return items

    def _show_scan(self, result) -> None:
        self._scanning = False
        self.scan_button.setEnabled(True)
        self.scan_button.setText("Scan again")
        self._clear()
        if result.get("error"):
            self.summary.setText(f"Scan failed: {result['error']}")
            return
        self._scanned = True
        snapshot = {item["id"]: item for item in result["snapshot"]}
        items = self._ordered(snapshot)
        self._known_installed = {item["id"] for item in items if item.get("installed")}
        missing = [item for item in items if not item.get("installed")]

        pip_ok, pip_reason = self.manager.can_use_pip()
        header = []
        if not pip_ok:
            header.append(pip_reason)
        english_models = ("stt.tiny.en", "stt.base.en", "stt.small.en")
        has_english_model = any(snapshot.get(cid, {}).get("installed") for cid in english_models)
        if not has_english_model:
            header.append(
                "No compatible Whisper model was found. Install an English model to enable microphone input."
            )
        for text in header:
            label = QLabel(text)
            label.setObjectName("Hint")
            label.setWordWrap(True)
            self.list_layout.insertWidget(self.list_layout.count() - 1, label)

        if not missing:
            label = QLabel("Everything needed for the selected Friday features is already available.")
            label.setObjectName("SectionTitle")
            label.setWordWrap(True)
            self.list_layout.insertWidget(self.list_layout.count() - 1, label)
        else:
            for item in missing:
                row = ComponentRow(item, self._handle)
                self._rows[item["id"]] = row
                self.list_layout.insertWidget(self.list_layout.count() - 1, row)

        self.summary.setText(
            f"Scan complete · {len(self._known_installed)} component(s) already installed · "
            f"{len(missing)} missing"
        )
        self._update_install_all(snapshot)

    def _update_install_all(self, snapshot: dict[str, dict] | None = None) -> None:
        if snapshot is None:
            snapshot = {item["id"]: item for item in self.manager.snapshot()}
        pending = [
            cid for cid in self.RECOMMENDED_IDS
            if cid in snapshot and not snapshot[cid].get("installed")
            and snapshot[cid].get("state") not in _ACTIVE
        ]
        self.install_all_button.setEnabled(bool(pending))

    # ----------------------------------------------------------------- live
    def _tick(self) -> None:
        if not self._rows or not self.isVisible():
            return
        snapshot = {item["id"]: item for item in self.manager.snapshot()}
        changed = False
        for component_id, row in self._rows.items():
            item = snapshot.get(component_id)
            if item is None:
                continue
            row.update_item(item)
            if item.get("installed") and component_id not in self._known_installed:
                self._known_installed.add(component_id)
                changed = True
        self._update_install_all(snapshot)
        if changed:
            self._on_changed()
            installed = len(self._known_installed)
            missing = sum(1 for cid in self._rows if cid not in self._known_installed)
            self.summary.setText(f"{installed} component(s) installed · {missing} still missing")

    # --------------------------------------------------------------- actions
    def _install_recommended(self) -> None:
        snapshot = {item["id"]: item for item in self.manager.snapshot()}
        todo = [
            cid for cid in self.RECOMMENDED_IDS
            if cid in snapshot and not snapshot[cid].get("installed")
            and snapshot[cid].get("state") not in _ACTIVE
        ]
        if not todo:
            return
        total_mb = sum(snapshot[cid].get("size_mb") or 0 for cid in todo)
        names = "\n".join(f"  • {snapshot[cid]['name']}" for cid in todo)
        answer = QMessageBox.question(
            self,
            "Install recommended components",
            f"Friday will download and install:\n\n{names}\n\nAbout {total_mb:.0f} MB in total. Continue?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        started = 0
        failures = []
        for cid in todo:
            ok, message = self.manager.start(cid)
            if ok:
                started += 1
            else:
                failures.append(f"{snapshot[cid]['name']}: {message}")
        self._on_message(f"Queued {started} installation(s). They run one after another.")
        for line in failures:
            self._on_message(line)
        self._tick()

    def _handle(self, action, component_id):
        if action == "download":
            ok, message = self.manager.start(component_id)
        elif action == "cancel":
            ok, message = self.manager.cancel(component_id)
        elif action == "remove":
            ok, message = self.manager.remove(component_id)
            if ok:
                self._on_changed()
        elif action == "instructions":
            item = next((x for x in self.manager.snapshot() if x["id"] == component_id), None)
            self._on_message(item.get("instructions", "") if item else "")
            return
        elif action == "select":
            item = next((x for x in self.manager.snapshot() if x["id"] == component_id), None)
            if item and item.get("category") == "stt":
                self.settings.set("speech.stt_model_id", item.get("model_id", ""), save=True)
                self.settings.set("speech.stt_model_path", "", save=True)
                message = f"Speech recognition set to {item['name']}."
                self._on_changed()
            else:
                message = "Component selected."
        else:
            return
        self._on_message(message)
        self._tick()
