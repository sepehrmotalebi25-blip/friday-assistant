"""Download manager UI: one row per component with real state and buttons."""
from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import discovery
from ..downloads.catalog import CATEGORY_LABELS
from . import theme

_ACTIVE = ("queued", "downloading", "verifying", "installing")


def _size_text(item: dict) -> str:
    size = item.get("size_mb")
    if item.get("kind") == "pip":
        return f"PyPI · ≈ {size:.0f} MB" if size else "PyPI"
    if not size:
        return "size confirmed at download"
    if size >= 1000:
        return f"≈ {size / 1000:.1f} GB"
    return f"≈ {size:.0f} MB"


class ComponentRow(QFrame):
    def __init__(self, item: dict, on_action: Callable[[str, str], None], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.component_id = item["id"]
        self.kind = item.get("kind", "files")
        self.category = item.get("category", "")
        self._on_action = on_action
        self._built_profile = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)

        header = QHBoxLayout()
        self._title = QLabel(item["name"])
        self._title.setObjectName("SectionTitle")
        self._meta = QLabel("")
        self._meta.setObjectName("Hint")
        self._meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self._title, 1)
        header.addWidget(self._meta)
        root.addLayout(header)

        self._description = QLabel(item.get("description", ""))
        self._description.setWordWrap(True)
        self._description.setObjectName("Hint")
        root.addWidget(self._description)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        self._bar.setVisible(False)
        root.addWidget(self._bar)

        self._status = QLabel("")
        self._status.setObjectName("Hint")
        self._status.setWordWrap(True)
        self._status.setVisible(False)
        root.addWidget(self._status)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self._primary = QPushButton("Download")
        self._primary.setObjectName("Primary")
        self._primary.clicked.connect(self._primary_clicked)
        self._cancel = QPushButton("Cancel")
        self._cancel.clicked.connect(lambda: self._on_action("cancel", self.component_id))
        self._remove = QPushButton("Remove")
        self._remove.setObjectName("Danger")
        self._remove.clicked.connect(lambda: self._on_action("remove", self.component_id))
        self._select = QPushButton("Use")
        self._select.clicked.connect(lambda: self._on_action("select", self.component_id))
        self._page = QPushButton("Open page")
        self._page.setObjectName("Quiet")
        self._page.clicked.connect(self._open_page)

        buttons.addWidget(self._primary)
        buttons.addWidget(self._cancel)
        buttons.addWidget(self._select)
        buttons.addWidget(self._remove)
        buttons.addWidget(self._page)
        buttons.addStretch(1)
        root.addLayout(buttons)

        self._homepage = item.get("homepage", "")
        self.update_item(item)

    def _open_page(self) -> None:
        if self._homepage:
            webbrowser.open(self._homepage, new=2)

    def _primary_clicked(self) -> None:
        if self.kind == "instructions":
            self._on_action("instructions", self.component_id)
        elif self.kind == "link":
            self._open_page()
        else:
            self._on_action("download", self.component_id)

    def update_item(self, item: dict) -> None:
        state = item.get("state", "idle")
        installed = bool(item.get("installed"))
        self.category = item.get("category", self.category)
        self._meta.setText(
            f"{CATEGORY_LABELS.get(item.get('category', ''), item.get('category', ''))} · "
            f"{item.get('language', '')} · {_size_text(item)}"
        )
        self._homepage = item.get("homepage", "") or self._homepage

        active = state in _ACTIVE
        self._bar.setVisible(active)
        self._status.setVisible(
            active or state in ("error", "done") or installed or bool(item.get("instructions"))
            or item.get("kind") == "pip"
        )

        if installed:
            self._primary.setText("Installed")
            self._primary.setEnabled(False)
            in_use = bool(item.get("in_use"))
            self._primary.setText("In use" if in_use else "Installed")
            removable = bool(item.get("removable", installed)) and not in_use
            self._remove.setVisible(
                removable
                and self.kind not in ("instructions", "link", "ollama_model", "pip")
            )
            selectable = item.get("category") == "tts_voice" or (
                item.get("category") == "stt"
            )
            self._select.setVisible(selectable and not in_use)
            path = item.get("path") or ""
            self._status.setText(f"Installed — {path}" if path else "Installed.")
            self._bar.setVisible(False)
        elif state == "error":
            self._primary.setText("Retry")
            self._primary.setEnabled(True)
            self._status.setText(f"Failed: {item.get('error', '')}")
        elif active:
            self._primary.setText("Working…")
            self._primary.setEnabled(False)
            percent = int(round(item.get("progress", 0.0) * 100))
            indeterminate = percent <= 0 and state in ("downloading", "installing", "queued")
            if indeterminate:
                self._bar.setRange(0, 0)  # busy indicator while the size is not yet known
            else:
                self._bar.setRange(0, 100)
                self._bar.setValue(percent)
            speed = item.get("speed_text") or ""
            detail = item.get("detail") or ""
            lead = "" if indeterminate else f"{percent}%"
            self._status.setText(" · ".join(part for part in (lead, speed, detail) if part))
        else:
            self._primary.setText(
                "Open page" if self.kind == "link" else ("Install" if self.kind == "pip" else "Download")
            )
            self._primary.setEnabled(True)
            if self.kind == "instructions":
                self._primary.setText("How to install")
                self._status.setText(item.get("instructions", ""))
            elif state == "cancelled":
                self._status.setText("Cancelled. Download resumes where it stopped.")
            elif self.kind == "pip":
                self._status.setText("Installs into the Python environment Friday is running in.")
            else:
                self._status.setText(item.get("instructions", "") if self.kind == "link" else "")

        self._cancel.setVisible(active)
        if not installed:
            self._remove.setVisible(False)
        in_use = installed and bool(item.get("in_use"))
        selectable = item.get("category") == "tts_voice" or (
            item.get("category") == "stt"
        )
        self._select.setVisible(installed and selectable and not in_use)
        self._page.setVisible(bool(self._homepage) and self.kind != "files")
        if item.get("license_note"):
            self.setToolTip(item["license_note"])


class DownloadsView(QWidget):
    def __init__(self, manager, settings, on_message=None, on_changed=None, parent=None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.settings = settings
        self._on_message = on_message or (lambda _text: None)
        self._on_changed = on_changed or (lambda: None)
        self._rows: dict[str, ComponentRow] = {}
        self._filter = "all"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        top = QHBoxLayout()
        label = QLabel("Components")
        label.setObjectName("SectionTitle")
        self._filter_box = QComboBox()
        self._filter_box.addItem("All components", "all")
        for key, text in CATEGORY_LABELS.items():
            self._filter_box.addItem(text, key)
        self._filter_box.currentIndexChanged.connect(self._apply_filter)
        top.addWidget(label)
        top.addStretch(1)
        top.addWidget(QLabel("Show:"))
        top.addWidget(self._filter_box)
        root.addLayout(top)

        storage = QHBoxLayout()
        self._path_label = QLabel("")
        self._path_label.setObjectName("Hint")
        change = QPushButton("Change folder…")
        change.clicked.connect(self._choose_dir)
        rescan = QPushButton("Rescan")
        rescan.clicked.connect(self.refresh)
        storage.addWidget(QLabel("Asset folder:"))
        storage.addWidget(self._path_label, 1)
        storage.addWidget(change)
        storage.addWidget(rescan)
        root.addLayout(storage)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._container = QWidget()
        self._container_layout = QVBoxLayout(self._container)
        self._container_layout.setContentsMargins(0, 0, 0, 0)
        self._container_layout.setSpacing(8)
        self._container_layout.addStretch(1)
        scroll.setWidget(self._container)
        root.addWidget(scroll, 1)

        note = QLabel(
            "Downloads try the official source first, then configured mirrors if it fails. "
            "Interrupted transfers can resume, and checksums are verified when available. "
            "Nothing is installed automatically; large models are never bundled with the app."
        )
        note.setObjectName("Hint")
        note.setWordWrap(True)
        root.addWidget(note)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(900)
        self.refresh()

    # ------------------------------------------------------------------- rows
    def _view_snapshot(self) -> list[dict]:
        """Add current-selection state for the download cards."""
        snapshot = self.manager.snapshot()
        asset_root = self.manager.assets_dir.resolve()
        active_engine = self.settings.get_str("tts.engine")
        active_voice = self.settings.get_str("tts.piper_voice")
        active_stt_model = self.settings.get_str("speech.stt_model_id")
        for item in snapshot:
            installed_path = str(item.get("path") or "")
            try:
                item["removable"] = (
                    bool(item.get("installed"))
                    and bool(installed_path)
                    and Path(installed_path).resolve().is_relative_to(asset_root)
                )
            except (OSError, RuntimeError):
                item["removable"] = False
            category = item.get("category")
            if category == "tts_voice":
                voice_id = str(item.get("id") or "").rsplit(".", 1)[-1]
                item["in_use"] = active_engine == "piper" and voice_id == active_voice
            elif category == "stt":
                item["in_use"] = bool(item.get("model_id")) and item.get("model_id") == active_stt_model
            else:
                item["in_use"] = False
        return snapshot

    def _build_rows(self, snapshot: list[dict]) -> None:
        for row in self._rows.values():
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        for item in snapshot:
            row = ComponentRow(item, self._handle)
            self._rows[item["id"]] = row
            self._container_layout.insertWidget(self._container_layout.count() - 1, row)
        self._apply_filter()

    def _apply_filter(self) -> None:
        self._filter = self._filter_box.currentData() or "all"
        for row in self._rows.values():
            row.setVisible(self._filter == "all" or row.category == self._filter)

    def refresh(self) -> None:
        snapshot = self._view_snapshot()
        if not self._rows:
            self._build_rows(snapshot)
        self._path_label.setText(str(self.manager.assets_dir))
        for item in snapshot:
            row = self._rows.get(item["id"])
            if row is not None:
                row.update_item(item)

    # ---------------------------------------------------------------- actions
    def _clear_rows(self) -> None:
        """Remove old component widgets while preserving the trailing stretch."""
        while self._container_layout.count() > 1:
            item = self._container_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._rows.clear()

    def _choose_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose the Friday asset folder")
        if not chosen:
            return
        self.settings.set("paths.assets_dir", chosen, save=True)
        self._clear_rows()
        self._on_message(f"Asset folder set to {chosen}")
        self._on_changed()
        self.refresh()

    def _handle(self, action: str, component_id: str) -> None:
        if action == "download":
            ok, message = self.manager.start(component_id)
            self._on_message(message)
        elif action == "cancel":
            ok, message = self.manager.cancel(component_id)
            self._on_message(message)
        elif action == "remove":
            ok, message = self.manager.remove(component_id)
            self._on_message(message)
            if ok:
                self._on_changed()
        elif action == "select":
            self._select(component_id)
        elif action == "instructions":
            item = next(
                (row for row in self.manager.snapshot() if row["id"] == component_id), None
            )
            if item and item.get("instructions"):
                self._on_message(item["instructions"])
        self.refresh()

    def _select(self, component_id: str) -> None:
        item = next((row for row in self.manager.snapshot() if row["id"] == component_id), None)
        if item is None:
            return
        if item["category"] == "stt" and item.get("model_id"):
            model_id = str(item["model_id"])
            english_only = discovery.is_english_only(model_id)
            self.settings.set("speech.stt_model_id", model_id, save=True)
            self.settings.set("speech.stt_model_path", "", save=True)
            mode = "English-only input" if english_only else "automatic language detection for Persian and English"
            self._on_message(
                f"Speech recognition set to {item['name']}. Friday will use {mode}."
            )
        elif item["category"] == "tts_voice":
            stem = item["id"].split(".")[-1]
            self.settings.set("tts.engine", "piper", save=True)
            self.settings.set("tts.piper_voice", stem, save=True)
            self._on_message(f"Voice set to {stem} (Piper).")
        self._on_changed()
