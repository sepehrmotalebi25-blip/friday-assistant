"""The main window: orb, HUD, quick controls and conversation."""
from __future__ import annotations

import threading
import time
from typing import Any

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCloseEvent, QKeySequence, QPainter, QPen, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..actions import ActionRequest
from ..actions import radios
from . import theme
from .chat import ChatPanel
from .hud import HudPanel
from .hotkey import PushToTalkHotkey
from .orb import OrbWidget
from .settings_dialog import SettingsDialog

_STATE_TEXT = {
    "idle": "IDLE",
    "listening": "LISTENING",
    "thinking": "THINKING",
    "speaking": "SPEAKING",
    "error": "NEEDS ATTENTION",
}


class _Bridge(QObject):
    """Carries assistant callbacks from worker threads into the GUI thread."""

    state = Signal(str)
    message = Signal(str, str)
    level = Signal(float)
    alert = Signal(str, str)
    snapshot = Signal(dict)


class _HudRoot(QWidget):
    """Deep-space grid background used by the Linux HUD reference."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QLinearGradient

        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, QColor("#02070d"))
        gradient.setColorAt(0.48, QColor("#041722"))
        gradient.setColorAt(1.0, QColor("#02070d"))
        painter.fillRect(self.rect(), gradient)

        glow = QRadialGradient(QPointF(self.width() * 0.53, self.height() * 0.48), max(self.width(), self.height()) * 0.58)
        glow.setColorAt(0.0, QColor(7, 48, 63, 105))
        glow.setColorAt(0.58, QColor(3, 21, 32, 48))
        glow.setColorAt(1.0, QColor(2, 7, 13, 0))
        painter.fillRect(self.rect(), glow)

        grid_pen = QPen(QColor(25, 227, 255, 13), 1)
        painter.setPen(grid_pen)
        spacing = 46
        for x in range(0, self.width(), spacing):
            painter.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), spacing):
            painter.drawLine(0, y, self.width(), y)

        scan_pen = QPen(QColor(25, 227, 255, 5), 1)
        painter.setPen(scan_pen)
        for y in range(0, self.height(), 4):
            painter.drawLine(0, y, self.width(), y)
        painter.end()


class _HudFrame(QFrame):
    """Sharp instrument panel with the four cyan corner markers from the HUD."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(25, 227, 255, 145), 1.2)
        painter.setPen(pen)
        margin, length = 1, 16
        w, h = self.width() - 2, self.height() - 2
        for x, y, dx, dy in (
            (margin, margin, 1, 1), (w, margin, -1, 1),
            (margin, h, 1, -1), (w, h, -1, -1),
        ):
            painter.drawLine(x, y, x + dx * length, y)
            painter.drawLine(x, y, x, y + dy * length)
        painter.end()


class CompactWindow(QWidget):
    """Small always-on-top companion window."""

    def __init__(self, assistant, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.assistant = assistant
        self.setObjectName("CompactPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedSize(360, 210)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        title = QLabel("F.R.I.D.A.Y.")
        title.setObjectName("StateLabel")
        self._status = QLabel("IDLE")
        self._status.setObjectName("Hint")
        close = QPushButton("×")
        close.setFixedSize(24, 24)
        close.setObjectName("Quiet")
        close.clicked.connect(self.hide)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._status)
        header.addWidget(close)
        layout.addLayout(header)

        self._orb = OrbWidget(120)
        layout.addWidget(self._orb, 0, Qt.AlignmentFlag.AlignHCenter)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Type, or hold the button…")
        self._input.returnPressed.connect(self._submit)
        layout.addWidget(self._input)

        buttons = QHBoxLayout()
        self._mic = QPushButton("Hold to talk")
        self._mic.pressed.connect(lambda: self.assistant.start_listening(hold=True))
        self._mic.released.connect(self.assistant.stop_listening)
        send = QPushButton("Send")
        send.setObjectName("Primary")
        send.clicked.connect(self._submit)
        buttons.addWidget(self._mic, 1)
        buttons.addWidget(send)
        layout.addLayout(buttons)

    def _submit(self) -> None:
        text = self._input.text().strip()
        if text:
            self._input.clear()
            self.assistant.submit(text)

    def set_state(self, state: str) -> None:
        self._orb.set_state(state)
        self._status.setText(_STATE_TEXT.get(state, state.upper()))

    def set_level(self, level: float) -> None:
        self._orb.set_level(level)


class MainWindow(QMainWindow):
    def __init__(self, settings, assistant, monitor, manager, credentials, voice, router, speech) -> None:
        super().__init__()
        self.settings = settings
        self.assistant = assistant
        self.monitor = monitor
        self.manager = manager
        self.credentials = credentials
        self.voice = voice
        self.router = router
        self.speech = speech
        self._allow_close = False
        self._tray_notice_shown = False
        self._latest: dict[str, Any] = {}

        self.setWindowTitle("F.R.I.D.A.Y.")
        self.setMinimumSize(1060, 640)
        self.resize(1320, 740)
        self.setWindowIcon(theme.make_icon())
        self._bridge = _Bridge(self)
        self._hotkey = PushToTalkHotkey(self)
        # The global shortcut used to be registered but never connected, so it did nothing.
        self._hotkey.pressed.connect(self._start_listening)
        self._shortcut: QShortcut | None = None

        self._build_ui()
        self._wire()
        self._build_tray()
        self._register_hotkey()

        if not self.settings.get_bool("app.first_run", True):
            self.chat.welcome(
                "Friday is ready. Speak English with the button below, or type in English or Persian — "
                "try \"battery\", \"system status\" or \"open notepad\"."
            )
        else:
            self.chat.welcome(
                "Welcome. Friday runs entirely on this PC.\n\n"
                "Start in Settings → Voice and Ears to pick a microphone and an English "
                "recognition model, then hold the button below and speak English. "
                "Typed chat supports English and Persian. "
                "Try: \"system status\", \"open notepad\", \"volume 40\"."
            )
            self.settings.set("app.first_run", False, save=True)

        self.compact = CompactWindow(assistant)
        self.compact.hide()
        self._greet()

    # --------------------------------------------------------------- building
    def _build_ui(self) -> None:
        root = _HudRoot()
        root.setObjectName("Root")
        self.setCentralWidget(root)

        page = QVBoxLayout(root)
        page.setContentsMargins(18, 12, 18, 14)
        page.setSpacing(11)

        # Header: identical information hierarchy to the Linux HUD.
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(16)
        brand = QLabel("F.R.I.D.A.Y.")
        brand.setObjectName("AppTitle")
        header.addWidget(brand)
        self.top_status = QLabel("INITIALIZING")
        self.top_status.setObjectName("TopStatus")
        header.addStretch(1)
        header.addWidget(self.top_status)
        self.clock_label = QLabel("--:--:--")
        self.clock_label.setObjectName("TopEyebrow")
        header.addWidget(self.clock_label)
        clear = QPushButton("CLEAR LOG")
        clear.setObjectName("Quiet")
        clear.clicked.connect(self._clear_chat)
        header.addWidget(clear)
        page.addLayout(header)

        content = QHBoxLayout()
        content.setSpacing(12)
        page.addLayout(content, 1)

        # Left rail: live transcript and text chat (English or Persian).
        left = _HudFrame()
        left.setObjectName("HUDPanel")
        left.setMinimumWidth(270)
        left.setMaximumWidth(360)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(13, 12, 13, 12)
        left_layout.setSpacing(8)
        transcript_head = QHBoxLayout()
        transcript_title = QLabel("TRANSCRIPT")
        transcript_title.setObjectName("MetricTitle")
        transcript_live = QLabel("LIVE")
        transcript_live.setObjectName("StateLabel")
        transcript_head.addWidget(transcript_title)
        transcript_head.addStretch(1)
        transcript_head.addWidget(transcript_live)
        left_layout.addLayout(transcript_head)
        self.chat = ChatPanel()
        self.chat.submitted.connect(self.assistant.submit)
        left_layout.addWidget(self.chat, 1)
        content.addWidget(left, 3)

        # Centre: the reactor/core is the visual focus, with state and live caption.
        centre = QWidget()
        centre.setObjectName("HUDCore")
        centre_layout = QVBoxLayout(centre)
        centre_layout.setContentsMargins(5, 4, 5, 4)
        centre_layout.setSpacing(5)
        core_head = QLabel("NEURAL INTERFACE  /  LOCAL SESSION")
        core_head.setObjectName("TopEyebrow")
        core_head.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        centre_layout.addWidget(core_head)
        self.orb = OrbWidget(380)
        self.orb.set_waveform_visible(self.settings.get_bool("ui.show_waveform", True))
        self.orb.setMinimumSize(330, 330)
        self.orb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        centre_layout.addWidget(self.orb, 1, Qt.AlignmentFlag.AlignHCenter)
        self.state_label = QLabel("STANDING BY")
        self.state_label.setObjectName("StateLabel")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        centre_layout.addWidget(self.state_label)
        self.orb_caption = QLabel("All systems are local. Ready when you are.")
        self.orb_caption.setObjectName("CoreCaption")
        self.orb_caption.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.orb_caption.setWordWrap(True)
        self.orb_caption.setMaximumHeight(58)
        centre_layout.addWidget(self.orb_caption)
        content.addWidget(centre, 5)

        # Right rail: telemetry and four practical quick controls.
        right = _HudFrame()
        right.setObjectName("HUDPanel")
        right.setMinimumWidth(225)
        right.setMaximumWidth(285)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 12, 12, 12)
        right_layout.setSpacing(7)
        system_head = QHBoxLayout()
        system_title = QLabel("SYSTEM")
        system_title.setObjectName("MetricTitle")
        system_live = QLabel("● ONLINE")
        system_live.setObjectName("StateLabel")
        system_head.addWidget(system_title)
        system_head.addStretch(1)
        system_head.addWidget(system_live)
        right_layout.addLayout(system_head)
        self.hud = HudPanel()
        right_layout.addWidget(self.hud, 1)
        quick_title = QLabel("QUICK ACCESS")
        quick_title.setObjectName("MetricTitle")
        right_layout.addWidget(quick_title)
        quick = QGridLayout()
        quick.setSpacing(5)
        self._screenshot_button = QPushButton("SCREENSHOT")
        self._screenshot_button.setObjectName("ActionTile")
        self._screenshot_button.clicked.connect(self._screenshot)
        self._mute_button = QPushButton("MUTE / VOLUME")
        self._mute_button.setObjectName("ActionTile")
        self._mute_button.clicked.connect(self._toggle_mute)
        self._wifi_button = QPushButton("WI-FI")
        self._wifi_button.setObjectName("ActionTile")
        self._wifi_button.clicked.connect(self._toggle_wifi)
        self._bt_button = QPushButton("BLUETOOTH")
        self._bt_button.setObjectName("ActionTile")
        self._bt_button.clicked.connect(self._toggle_bluetooth)
        for button in (self._screenshot_button, self._mute_button, self._wifi_button, self._bt_button):
            button.setMinimumHeight(30)
        quick.addWidget(self._screenshot_button, 0, 0)
        quick.addWidget(self._mute_button, 0, 1)
        quick.addWidget(self._wifi_button, 1, 0)
        quick.addWidget(self._bt_button, 1, 1)
        right_layout.addLayout(quick)
        content.addWidget(right, 2)

        # Bottom command rail mirrors the Linux HUD footer.
        footer = _HudFrame()
        footer.setObjectName("HUDPanel")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 7, 10, 7)
        footer_layout.setSpacing(8)
        self.ptt_button = QPushButton("TALK  ·  HOLD")
        self.ptt_button.setObjectName("Primary")
        self.ptt_button.setMinimumWidth(165)
        self.ptt_button.setMinimumHeight(40)
        self.ptt_button.pressed.connect(lambda: self.assistant.start_listening(hold=True))
        self.ptt_button.released.connect(self.assistant.stop_listening)
        footer_layout.addWidget(self.ptt_button)
        self.wake_toggle = QPushButton("WAKE WORD: OFF")
        self.wake_toggle.clicked.connect(self._toggle_wake_word)
        footer_layout.addWidget(self.wake_toggle)
        self.hint = QLabel("English voice input only  ·  Type in English or Persian")
        self.hint.setObjectName("Hint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer_layout.addWidget(self.hint, 1)
        settings_button = QPushButton("SETTINGS")
        settings_button.clicked.connect(self.open_settings)
        footer_layout.addWidget(settings_button)
        stop_button = QPushButton("STOP")
        stop_button.setObjectName("Danger")
        stop_button.clicked.connect(self._stop_current)
        footer_layout.addWidget(stop_button)
        page.addWidget(footer)

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()
        self.hud.set_aux(
            self.settings.get_str("ai.ollama_model", "--") or "--",
            self.settings.get_str("speech.stt_model_id", "tiny.en") or "tiny.en",
        )
        self._sync_wake_button()

    def _update_clock(self) -> None:
        self.clock_label.setText(time.strftime("%H:%M:%S"))

    def _stop_current(self) -> None:
        if self.assistant.recorder.is_recording:
            self.assistant.cancel_listening()
        else:
            self.assistant.stop_speaking()

    def _sync_wake_button(self) -> None:
        enabled = self.settings.get_bool("wake.enabled", False)
        self.wake_toggle.setText("WAKE WORD: ON" if enabled else "WAKE WORD: OFF")
        self.wake_toggle.setObjectName("Primary" if enabled else "Quiet")
        self.wake_toggle.style().unpolish(self.wake_toggle)
        self.wake_toggle.style().polish(self.wake_toggle)

    def _toggle_wake_word(self) -> None:
        if self.settings.get_bool("wake.enabled", False):
            self.assistant.disable_wake_word()
            self.settings.set("wake.enabled", False, save=True)
            self.chat.add("system", "Wake word disabled.")
        else:
            ok, message = self.assistant.enable_wake_word()
            if ok:
                self.settings.set("wake.enabled", True, save=True)
                self.chat.add("system", "Wake word enabled.")
            else:
                self.chat.add("error", message)
        self._sync_wake_button()

    def _wire(self) -> None:
        self.assistant.on_state = self._bridge.state.emit
        self.assistant.on_message = self._bridge.message.emit
        self.assistant.on_level = self._bridge.level.emit
        self.assistant.on_alert = self._bridge.alert.emit
        self._bridge.state.connect(self._on_state)
        self._bridge.message.connect(self._on_message)
        self._bridge.level.connect(self._on_level)
        self._bridge.alert.connect(self._on_alert)

    def attach_monitor(self) -> None:
        """Route monitor updates through the GUI thread."""
        self.monitor.on_snapshot = self._bridge.snapshot.emit
        self._bridge.snapshot.connect(self._on_snapshot)
        self.monitor.on_alert = self.assistant.report_alert

    # -------------------------------------------------------------------- tray
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(theme.make_icon(64), self)
        self.tray.setToolTip("Friday — local assistant")
        menu = QMenu()
        show_action = QAction("Show Friday", self)
        show_action.triggered.connect(self.show_window)
        listen_action = QAction("Start listening", self)
        listen_action.triggered.connect(self._start_listening)
        self._compact_action = QAction("Compact window", self)
        self._compact_action.setCheckable(True)
        self._compact_action.triggered.connect(self._toggle_compact)
        settings_action = QAction("Settings…", self)
        settings_action.triggered.connect(self.open_settings)
        quit_action = QAction("Quit Friday", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(show_action)
        menu.addAction(listen_action)
        menu.addAction(self._compact_action)
        menu.addSeparator()
        menu.addAction(settings_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()
        self._tray_menu = menu

    def _tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

    def _toggle_compact(self) -> None:
        if self.compact.isVisible():
            self.compact.hide()
            self._compact_action.setChecked(False)
        else:
            self.compact.show()
            if self.settings.get_bool("ui.always_on_top_compact", True):
                self.compact.raise_()
            self._compact_action.setChecked(True)

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.chat.focus_input()

    # ----------------------------------------------------------------- signals
    def _on_state(self, state: str) -> None:
        self.orb.set_state(state)
        state_text = _STATE_TEXT.get(state, state.upper())
        self.state_label.setText(f"{state_text} · {'ACTIVE' if state != 'idle' else 'STANDING BY'}")
        if hasattr(self, "top_status"):
            self.top_status.setText(f"● {state_text}")
        colour = theme.color_for_state(state)
        self.state_label.setStyleSheet(f"color: {colour.name()}; letter-spacing: 2px; font-size: 9pt;")
        if state == "listening":
            self.ptt_button.setText("LISTENING — RELEASE TO SEND")
            self.hint.setText("The microphone indicator is lit while Friday listens.")
        else:
            self.ptt_button.setText("HOLD TO TALK")
            self.hint.setText("Push-to-talk is global: it works while other apps have focus.")
        self.compact.set_state(state)
        self.chat.set_busy(state == "thinking")

    def _on_message(self, role: str, text: str) -> None:
        self.chat.add(role, text)
        if role == "friday":
            self.orb_caption.setText(text[:220] + ("…" if len(text) > 220 else ""))

    def _on_level(self, level: float) -> None:
        self.orb.set_level(level)
        self.compact.set_level(level)
        if hasattr(self, "hud"):
            self.hud.set_mic(level)

    def _on_alert(self, severity: str, text: str) -> None:
        self.chat.add("alert", text)
        try:
            icon = (
                QSystemTrayIcon.MessageIcon.Warning
                if severity in ("warning", "critical")
                else QSystemTrayIcon.MessageIcon.Information
            )
            self.tray.showMessage("Friday", text, icon, 8000)
        except Exception:  # pragma: no cover - notifications are best effort
            pass

    def _on_snapshot(self, data: dict) -> None:
        self._latest = data
        self.hud.update_snapshot(data)
        self.hud.set_aux(
            self.settings.get_str("ai.ollama_model", "--") or "--",
            self.settings.get_str("speech.stt_model_id", "tiny.en") or "tiny.en",
        )

    def snapshot(self) -> dict[str, Any]:
        return dict(self._latest)

    # ---------------------------------------------------------------- actions
    def _run_action(self, request: ActionRequest) -> None:
        threading.Thread(
            target=self.assistant.run_action, args=(request,), daemon=True
        ).start()

    def _screenshot(self) -> None:
        self._run_action(ActionRequest("screenshot.capture"))

    def _toggle_mute(self) -> None:
        from ..actions import volume

        def work() -> None:
            muted = volume.get_mute()
            self._run_action(ActionRequest("volume.mute", {"muted": not bool(muted)}))

        threading.Thread(target=work, daemon=True).start()

    def _toggle_wifi(self) -> None:
        def work() -> None:
            state = radios.wifi_state()
            if state is None:
                self._bridge.message.emit("error", "No wireless adapter was found on this machine.")
                return
            self._run_action(ActionRequest("wifi.set", {"enabled": not state["enabled"]}))

        threading.Thread(target=work, daemon=True).start()

    def _toggle_bluetooth(self) -> None:
        def work() -> None:
            state = radios.bluetooth_state()
            if state is None:
                self._bridge.message.emit("error", "No Bluetooth radio was found on this machine.")
                return
            self._run_action(ActionRequest("bluetooth.set", {"enabled": not state["enabled"]}))

        threading.Thread(target=work, daemon=True).start()

    def _start_listening(self) -> None:
        """Hotkey / tray: start, or finish the current utterance. Ends automatically on silence."""
        self.assistant.toggle_listening()

    def _clear_chat(self) -> None:
        self.chat.clear()
        self.assistant.clear_history()
        self.chat.welcome("Conversation cleared. I'm still listening when you need me.")

    def _greet(self) -> None:
        """Speak the startup greeting after the window is visible, without blocking Qt."""
        if self.settings.get_bool("tts.speak_on_startup", True):
            QTimer.singleShot(850, self._speak_startup_greeting)
            return
        language = self.assistant.preferred_language()
        language = "en" if language == "auto" else language
        message = self.voice.pick("startup", language) or "Friday is ready."
        self.chat.add("friday", message)

    def _speak_startup_greeting(self) -> None:
        language = self.assistant.preferred_language()
        language = "en" if language == "auto" else language
        threading.Thread(
            target=self.assistant.startup_greeting,
            args=(language,),
            name="friday-startup-greeting",
            daemon=True,
        ).start()

    # ---------------------------------------------------------------- settings
    def _register_hotkey(self) -> None:
        shortcut = self.settings.get_str("speech.ptt_hotkey", "ctrl+alt+space")
        if self.settings.get_bool("speech.ptt_global", True):
            ok, error = self._hotkey.register(shortcut, QApplication.instance())
            if ok:
                self.hint.setText(f"Push-to-talk: {shortcut.upper()} works anywhere, or hold the button.")
                return
            self.hint.setText(f"Global shortcut unavailable ({error}) — hold the button instead.")
        if self._shortcut is None:
            self._shortcut = QShortcut(QKeySequence("Ctrl+Alt+Space"), self)
            self._shortcut.activated.connect(self._start_listening)

    def open_settings(self) -> None:
        dialog = SettingsDialog(
            self.settings,
            self.credentials,
            self.speech,
            self.router,
            self.manager,
            voice=self.voice,
            on_saved=self._apply_settings,
            on_message=lambda text: self._on_message("system", text),
            parent=self,
        )
        dialog.exec()

    def _apply_settings(self) -> None:
        if hasattr(self, "orb"):
            self.orb.set_waveform_visible(self.settings.get_bool("ui.show_waveform", True))
        if self.voice is not None:
            self.voice.reload()
        self.assistant.refresh()
        self._register_hotkey()
        if self.settings.get_bool("wake.enabled", False):
            ok, message = self.assistant.enable_wake_word()
            if not ok:
                self._on_message("error", message)
        else:
            self.assistant.disable_wake_word()
        if hasattr(self, "wake_toggle"):
            self._sync_wake_button()
        self._on_message("system", "Settings saved.")

    # --------------------------------------------------------------- lifecycle
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt naming
        if self._allow_close or not self.settings.get_bool("app.minimize_to_tray", True):
            self._shutdown()
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._tray_notice_shown:
            self._tray_notice_shown = True
            try:
                self.tray.showMessage(
                    "Friday is still running",
                    "The microphone is idle. Use the tray icon to bring the window back.",
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )
            except Exception:  # pragma: no cover
                pass

    def quit_app(self) -> None:
        self._allow_close = True
        self._shutdown()
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _shutdown(self) -> None:
        try:
            self._hotkey.unregister(QApplication.instance())
        except Exception:  # pragma: no cover
            pass
        try:
            self.assistant.shutdown()
        except Exception:  # pragma: no cover
            pass
        try:
            self.monitor.stop()
        except Exception:  # pragma: no cover
            pass
        try:
            self.manager.shutdown()
        except Exception:  # pragma: no cover
            pass
        try:
            self.tray.hide()
        except Exception:  # pragma: no cover
            pass
