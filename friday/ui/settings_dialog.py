"""Settings: nine sections, every control wired to a real setting."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, autostart, discovery, logging_setup, paths, personality as personality_module
from ..actions import describe_actions
from ..actions.devices import consent_state
from ..actions.web import open_settings as open_windows_settings
from ..ai.router import API_KEY_NAME
from ..speech import list_input_devices, wake_status
from . import theme
from .downloads_view import DownloadsView
from .install_needed import InstallNeededView

log = logging_setup.get("settings")


class _Job(QObject):
    """One background call with its own completion signal."""

    done = Signal(object)


class _Async(QObject):
    """Runs a slow call off the GUI thread and delivers the result safely.

    Each call gets a fresh job object, so a second call never re-triggers an
    earlier handler (which a shared signal with stacked lambdas would).
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def run(self, func: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        job = _Job(self)  # parented to the dialog, so it lives until the dialog closes
        job.done.connect(on_done, Qt.ConnectionType.QueuedConnection)

        def work() -> None:
            try:
                result: Any = func()
            except Exception as exc:  # noqa: BLE001 - reported to the user
                result = exc
            job.done.emit(result)

        threading.Thread(target=work, daemon=True).start()


class _Tab:
    """A scrollable form page."""

    def __init__(self) -> None:
        self.page = QWidget()
        self.page.setObjectName("SettingsPage")
        self.page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.page.setAutoFillBackground(True)
        page_palette = self.page.palette()
        page_palette.setColor(QPalette.ColorRole.Window, QColor(theme.BG_ALT))
        self.page.setPalette(page_palette)
        self.outer = QVBoxLayout(self.page)
        self.outer.setContentsMargins(18, 16, 18, 16)
        self.outer.setSpacing(10)
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.form.setHorizontalSpacing(18)
        self.form.setVerticalSpacing(9)
        self.outer.addLayout(self.form)
        self.outer.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("SettingsScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.page)
        self.scroll.viewport().setAutoFillBackground(True)
        viewport_palette = self.scroll.viewport().palette()
        viewport_palette.setColor(QPalette.ColorRole.Window, QColor(theme.BG_ALT))
        self.scroll.viewport().setPalette(viewport_palette)

    def add(self, label: str, widget: QWidget, hint: str = "") -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(widget)
        if hint:
            note = QLabel(hint)
            note.setObjectName("Hint")
            note.setWordWrap(True)
            layout.addWidget(note)
        self.form.addRow(QLabel(label), holder)
        return widget

    def add_wide(self, widget: QWidget) -> QWidget:
        self.form.addRow(widget)
        return widget

    def note(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Hint")
        label.setWordWrap(True)
        self.outer.addWidget(label)
        return label

    def widget(self) -> QScrollArea:
        return self.scroll


def _combo(choices: list[tuple[str, Any]], current: Any = None) -> QComboBox:
    box = QComboBox()
    for text, value in choices:
        box.addItem(text, value)
    if current is not None:
        index = box.findData(current)
        if index >= 0:
            box.setCurrentIndex(index)
    return box


def _browse_button(parent: QWidget, target: QLineEdit, directory: bool = True) -> QPushButton:
    button = QPushButton("Browse…")

    def choose() -> None:
        if directory:
            chosen = QFileDialog.getExistingDirectory(parent, "Choose a folder", target.text())
        else:
            chosen, _filter = QFileDialog.getOpenFileName(parent, "Choose a file", target.text())
        if chosen:
            target.setText(chosen)

    button.clicked.connect(choose)
    return button


class SettingsDialog(QDialog):
    def __init__(
        self,
        settings,
        credentials,
        speech,
        router,
        manager,
        voice=None,
        on_saved: Callable[[], None] | None = None,
        on_message: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_data = settings
        self.credentials = credentials
        self.speech = speech
        self.router = router
        self.manager = manager
        self.voice = voice
        self._on_saved = on_saved or (lambda: None)
        self._on_message = on_message or (lambda _text: None)
        self._async = _Async(self)

        self.setObjectName("SettingsDialog")
        self.setWindowTitle("F.R.I.D.A.Y. · Settings")
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(1060, max(900, available.width() - 40))
            height = min(700, max(580, available.height() - 36))
        else:
            width, height = 1000, 660
        self.setMinimumSize(min(980, width), min(600, height))
        self.resize(width, height)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)

        heading = QFrame()
        heading.setObjectName("Topbar")
        heading_layout = QVBoxLayout(heading)
        heading_layout.setContentsMargins(16, 10, 16, 10)
        heading_layout.setSpacing(3)
        heading_title = QLabel("SYSTEM CONFIGURATION")
        heading_title.setObjectName("PageTitle")
        heading_subtitle = QLabel("Tune the core, voice, personality and desktop systems.")
        heading_subtitle.setObjectName("PageSubtitle")
        heading_layout.addWidget(heading_title)
        heading_layout.addWidget(heading_subtitle)
        layout.addWidget(heading)

        shell = QFrame()
        shell.setObjectName("SettingsShell")
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(8, 8, 8, 8)
        shell_layout.setSpacing(10)

        nav_panel = QFrame()
        nav_panel.setObjectName("SettingsNavPanel")
        nav_panel.setFixedWidth(184)
        nav_layout = QVBoxLayout(nav_panel)
        nav_layout.setContentsMargins(8, 10, 8, 10)
        nav_layout.setSpacing(8)
        nav_heading = QLabel("CONFIGURATION")
        nav_heading.setObjectName("SettingsNavHeading")
        nav_layout.addWidget(nav_heading)
        self.nav_list = QListWidget()
        self.nav_list.setObjectName("SettingsNavigation")
        self.nav_list.setSpacing(3)
        nav_layout.addWidget(self.nav_list, 1)

        self.tabs = QStackedWidget()
        self.tabs.setObjectName("SettingsContent")
        tab_specs = [
            ("general", self._general_tab(), "GENERAL", "Startup, chat language and application behaviour"),
            ("persona", self._persona_tab(), "PERSONA", "Friday's character, wit and spoken style"),
            ("ai", self._ai_tab(), "INTELLIGENCE", "Local and cloud language models"),
            ("voice", self._voice_tab(), "VOICE & EARS", "English-only microphone input and spoken output"),
            ("wake", self._wake_tab(), "WAKE WORD", "Wake engine, model and sensitivity"),
            ("downloads", self._downloads_tab(), "DOWNLOADS", "Install, update and remove optional components"),
            ("install", self._install_needed_tab(), "COMPONENTS", "Scan for missing runtime components"),
            ("monitor", self._monitor_tab(), "MONITOR", "System telemetry and alert thresholds"),
            ("devices", self._devices_tab(), "DEVICES", "Microphone permissions and hardware radios"),
            ("privacy", self._privacy_tab(), "PRIVACY", "Local processing, permissions and data"),
            ("about", self._about_tab(), "ABOUT", "Build, runtime and licence information"),
        ]
        self._tab_index: dict[str, int] = {}
        for key, widget, label, tooltip in tab_specs:
            index = self.tabs.addWidget(widget)
            item = QListWidgetItem(label)
            item.setToolTip(tooltip)
            self.nav_list.addItem(item)
            self._tab_index[key] = index
            if key == "install":
                self._install_tab_index = index
            elif key == "downloads":
                self._downloads_tab_index = index
        self.nav_list.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.nav_list.setCurrentRow)
        self.nav_list.setCurrentRow(self._tab_index["general"])
        shell_layout.addWidget(nav_panel)
        shell_layout.addWidget(self.tabs, 1)
        layout.addWidget(shell, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("Primary")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load_voices()

    # ---------------------------------------------------------- Install needed
    def _install_needed_tab(self) -> QWidget:
        self.install_needed_view = InstallNeededView(
            self.manager,
            self.settings_data,
            on_message=self._on_message,
            on_changed=self._on_saved,
        )
        return self.install_needed_view

    # ---------------------------------------------------------------- General
    def _general_tab(self) -> QWidget:
        tab = _Tab()
        self.start_with_windows = QCheckBox("Start Friday when I sign in to Windows")
        self.start_with_windows.setChecked(autostart.is_enabled())
        tab.add("Startup", self.start_with_windows, "Adds Friday to your own Windows startup entry.")

        self.speak_on_startup = QCheckBox("Speak a short greeting when Friday starts")
        self.speak_on_startup.setChecked(self.settings_data.get_bool("tts.speak_on_startup", True))
        tab.add("Greeting", self.speak_on_startup, "Friday will greet you aloud after the window appears.")

        self.minimize_to_tray = QCheckBox("Keep running in the system tray when the window closes")
        self.minimize_to_tray.setChecked(self.settings_data.get_bool("app.minimize_to_tray", True))
        tab.add("Tray", self.minimize_to_tray)

        self.start_minimised = QCheckBox("Start minimised (tray only)")
        self.start_minimised.setChecked(self.settings_data.get_bool("app.start_minimised", False))
        tab.add("", self.start_minimised)

        self.language = _combo(
            [("Automatic — match typed messages", "auto"), ("English", "en"), ("Persian (فارسی)", "fa")],
            self.settings_data.get_str("assistant.reply_language", "auto"),
        )
        tab.add(
            "Reply language", self.language,
            "Applies to typed chat and Friday's spoken replies. Microphone recognition remains English-only.",
        )

        self.show_waveform = QCheckBox("Show the waveform under the orb")
        self.show_waveform.setChecked(self.settings_data.get_bool("ui.show_waveform", True))
        tab.add("Interface", self.show_waveform)

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        open_config = QPushButton("Open settings folder")
        open_config.clicked.connect(lambda: self._open_path(paths.roaming_dir()))
        edit_personality = QPushButton("Edit personality file")
        edit_personality.clicked.connect(lambda: self._open_path(paths.personality_file()))
        row_layout.addWidget(open_config)
        row_layout.addWidget(edit_personality)
        row_layout.addStretch(1)
        tab.add("Files", row, f"Personality: {paths.personality_file()}")
        tab.note(
            "Friday's personality and every spoken line live in that single JSON file. "
            "Edit it, then reopen Friday to hear the change."
        )
        return tab.widget()

    # ------------------------------------------------------------------ Persona
    def _persona_tab(self) -> QWidget:
        profile_path = personality_module.ensure_user_profile()
        try:
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            profile = {}
        self._persona_profile_path = profile_path
        style = profile.get("style", {}) if isinstance(profile.get("style"), dict) else {}

        tab = _Tab()
        self.persona_title = QLineEdit(str(profile.get("title") or "sir"))
        self.persona_title.setPlaceholderText("sir (leave blank for no title)")
        tab.add("Form of address", self.persona_title, "Used occasionally, never forced into every reply.")

        self.persona_wit = QSlider(Qt.Orientation.Horizontal)
        self.persona_wit.setRange(0, 100)
        self.persona_wit.setValue(max(0, min(100, int(style.get("wit", 78)))))
        self.persona_wit_label = QLabel(f"{self.persona_wit.value()} / 100")
        self.persona_wit.valueChanged.connect(lambda value: self.persona_wit_label.setText(f"{value} / 100"))
        wit_row = QWidget(); wit_layout = QHBoxLayout(wit_row); wit_layout.setContentsMargins(0, 0, 0, 0)
        wit_layout.addWidget(self.persona_wit, 1); wit_layout.addWidget(self.persona_wit_label)
        tab.add("Dry British wit", wit_row, "Low = understated and serious. High = sharper, still polite and never insulting.")

        self.persona_warmth = QSlider(Qt.Orientation.Horizontal)
        self.persona_warmth.setRange(0, 100)
        self.persona_warmth.setValue(max(0, min(100, int(style.get("warmth", 72)))))
        self.persona_warmth_label = QLabel(f"{self.persona_warmth.value()} / 100")
        self.persona_warmth.valueChanged.connect(lambda value: self.persona_warmth_label.setText(f"{value} / 100"))
        warmth_row = QWidget(); warmth_layout = QHBoxLayout(warmth_row); warmth_layout.setContentsMargins(0, 0, 0, 0)
        warmth_layout.addWidget(self.persona_warmth, 1); warmth_layout.addWidget(self.persona_warmth_label)
        tab.add("Warmth", warmth_row, "Controls how friendly and reassuring Friday sounds.")

        self.persona_detail = QSlider(Qt.Orientation.Horizontal)
        self.persona_detail.setRange(0, 100)
        self.persona_detail.setValue(max(0, min(100, int(style.get("detail", 35)))))
        self.persona_detail_label = QLabel(f"{self.persona_detail.value()} / 100")
        self.persona_detail.valueChanged.connect(lambda value: self.persona_detail_label.setText(f"{value} / 100"))
        detail_row = QWidget(); detail_layout = QHBoxLayout(detail_row); detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(self.persona_detail, 1); detail_layout.addWidget(self.persona_detail_label)
        tab.add("Answer detail", detail_row, "Low = brief spoken replies. High = more context when the task needs it.")

        self.speak_replies = QCheckBox("Speak Friday's replies aloud")
        self.speak_replies.setChecked(self.settings_data.get_bool("tts.speak_replies", True))
        tab.add("Voice output", self.speak_replies, "Persian typed replies use the installed Persian Piper voice; English uses the selected Windows voice.")

        preview = QLabel(
            "FRIDAY PROFILE  ·  WARM  /  COMPOSED  /  DRY-WITTED\n"
            "English microphone input only  ·  English and Persian typed chat  ·  Language-matched spoken replies"
        )
        preview.setObjectName("Hint")
        preview.setWordWrap(True)
        tab.add_wide(preview)
        tab.note("These controls change the system prompt and phrase bank used by the assistant. Save settings, then send a new message for the new style to take effect.")
        return tab.widget()

    def _save_persona_profile(self) -> bool:
        try:
            try:
                profile = json.loads(self._persona_profile_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                profile = {}
            profile.setdefault("version", 2)
            profile["title"] = self.persona_title.text().strip()
            style = profile.setdefault("style", {})
            style["wit"] = self.persona_wit.value()
            style["warmth"] = self.persona_warmth.value()
            style["detail"] = self.persona_detail.value()
            self._persona_profile_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._persona_profile_path.with_suffix(".json.tmp")
            temp.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(self._persona_profile_path)
            return True
        except OSError:
            return False

    # --------------------------------------------------------------------- AI
    def _ai_tab(self) -> QWidget:
        tab = _Tab()
        self.provider = _combo(
            [("Local (Ollama on this PC)", "local"), ("Cloud (OpenAI-compatible API)", "cloud")],
            self.settings_data.get_str("ai.provider", "local"),
        )
        tab.add("Provider", self.provider, "System controls never depend on an AI model being available.")

        self.ollama_url = QLineEdit(self.settings_data.get_str("ai.ollama_url", "http://127.0.0.1:11434"))
        tab.add("Ollama address", self.ollama_url)

        status_row = QWidget()
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        self.ollama_status = QLabel("Checking…")
        self.ollama_status.setObjectName("Hint")
        check = QPushButton("Check now")
        check.clicked.connect(self._check_ollama)
        install = QPushButton("Get Ollama")
        install.setObjectName("Quiet")
        install.clicked.connect(lambda: webbrowser.open("https://ollama.com/download/windows", new=2))
        status_layout.addWidget(self.ollama_status, 1)
        status_layout.addWidget(check)
        status_layout.addWidget(install)
        tab.add("Status", status_row)

        self.ollama_model = _combo([("(no models found yet)", "")], self.settings_data.get_str("ai.ollama_model"))
        tab.add("Local model", self.ollama_model, "Models are never downloaded automatically.")
        tab.add("", QLabel(""))

        self.cloud_endpoint = QLineEdit(self.settings_data.get_str("ai.cloud_endpoint"))
        tab.add("API endpoint", self.cloud_endpoint, "Example: https://api.openai.com/v1")
        self.cloud_model = QLineEdit(self.settings_data.get_str("ai.cloud_model"))
        tab.add("Model name", self.cloud_model)

        key_row = QWidget()
        key_layout = QHBoxLayout(key_row)
        key_layout.setContentsMargins(0, 0, 0, 0)
        self.cloud_key = QLineEdit()
        self.cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_key.setPlaceholderText(
            "A key is already stored" if self._has_key() else "Paste the API key"
        )
        clear_key = QPushButton("Forget key")
        clear_key.clicked.connect(self._clear_key)
        key_layout.addWidget(self.cloud_key, 1)
        key_layout.addWidget(clear_key)
        tab.add("API key", key_row, "Encrypted with Windows DPAPI for your user account only.")

        self.cloud_consent = QCheckBox("I understand that cloud answers send my message off this PC")
        self.cloud_consent.setChecked(self.settings_data.get_bool("ai.cloud_consent", False))
        tab.add("Cloud consent", self.cloud_consent)

        self.temperature = QSlider(Qt.Orientation.Horizontal)
        self.temperature.setRange(0, 20)
        self.temperature.setValue(int(self.settings_data.get_float("ai.temperature", 0.7) * 10))
        tab.add("Creativity", self.temperature, "0 = very literal, 2 = very loose.")

        test = QPushButton("Test the selected provider")
        test.clicked.connect(self._test_provider)
        tab.add("", test)
        return tab.widget()

    def _has_key(self) -> bool:
        try:
            return bool(self.credentials.get(API_KEY_NAME))
        except Exception:  # pragma: no cover
            return False

    def _clear_key(self) -> None:
        try:
            self.credentials.delete(API_KEY_NAME)
            self._on_message("The stored API key was removed.")
        except Exception as exc:  # pragma: no cover
            self._on_message(f"Could not remove the key: {exc}")
        self.cloud_key.clear()
        self.cloud_key.setPlaceholderText("No key stored")

    def _check_ollama(self) -> None:
        url = self.ollama_url.text().strip()
        self.ollama_status.setText("Checking…")
        from ..ai.ollama import OllamaClient

        def work() -> Any:
            client = OllamaClient(url, timeout=5)
            if not client.is_available():
                return None
            return client.models()

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self.ollama_status.setText(f"Error: {result}")
                return
            if result is None:
                self.ollama_status.setText("Not reachable — is Ollama running?")
                return
            self.ollama_status.setText(f"Connected · {len(result)} model(s)")
            current = self.ollama_model.currentData()
            self.ollama_model.clear()
            for name in result:
                self.ollama_model.addItem(name, name)
            if not result:
                self.ollama_model.addItem("(no models pulled yet)", "")
            elif current:
                index = self.ollama_model.findData(current)
                if index >= 0:
                    self.ollama_model.setCurrentIndex(index)

        self._async.run(work, done)

    def _test_provider(self) -> None:
        provider = self.provider.currentData()
        self._on_message("Testing the AI provider…")
        if provider == "cloud":
            key = self.cloud_key.text().strip()
            endpoint = self.cloud_endpoint.text().strip()
            model = self.cloud_model.text().strip()
            from ..ai.openai_compat import CloudClient

            def work_cloud() -> Any:
                client = CloudClient(endpoint, key or self.credentials.get(API_KEY_NAME), model)
                return client.chat([{"role": "user", "content": "Reply with the single word: ready"}], 0.0, 16)

            def done_cloud(result: Any) -> None:
                text = f"Cloud test failed: {result}" if isinstance(result, Exception) else f"Cloud replied: {result}"
                self._on_message(text)

            self._async.run(work_cloud, done_cloud)
            return

        from ..ai.ollama import OllamaClient

        url = self.ollama_url.text().strip()
        model = self.ollama_model.currentData() or ""

        def work() -> Any:
            client = OllamaClient(url, timeout=60)
            return client.chat(
                [{"role": "user", "content": "Reply with the single word: ready"}],
                model or (client.models() or [""])[0],
                0.0,
                16,
            )

        def done(result: Any) -> None:
            text = f"Local test failed: {result}" if isinstance(result, Exception) else f"Local model replied: {result}"
            self._on_message(text)

        self._async.run(work, done)

    # ------------------------------------------------------------------ Voice
    def _voice_tab(self) -> QWidget:
        tab = _Tab()
        all_installed = discovery.discover_whisper_models(self.settings_data)
        installed = dict(all_installed)
        choices = [("(choose an installed Whisper model)", "")]
        for model_id in sorted(installed):
            mode = "English only" if discovery.is_english_only(model_id) else "Multilingual · auto-detect"
            choices.append((f"{model_id} · {mode} — {installed[model_id]}", model_id))
        current = self.settings_data.get_str("speech.stt_model_id", "small.en")
        if current and current not in installed:
            choices.append((f"{current} (not found on disk)", current))
        self.stt_model = _combo(choices, current)
        tab.add(
            "Recognition model",
            self.stt_model,
            "English-only .en models listen for English. Multilingual Tiny, Base and Small models can automatically detect spoken Persian or English. Base is a good starting point; Small is more accurate but slower and uses more memory.",
        )

        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        self.stt_path = QLineEdit(self.settings_data.get_str("speech.stt_model_path"))
        self.stt_path.setPlaceholderText("Optional: an existing model folder")
        path_layout.addWidget(self.stt_path, 1)
        path_layout.addWidget(_browse_button(self, self.stt_path, directory=True))
        tab.add("Model folder", path_row, "Point this at a folder containing model.bin and config.json.")

        self.compute_type = _combo(
            [("int8 — fastest on CPU (recommended)", "int8"), ("float32 — most accurate, slower", "float32")],
            self.settings_data.get_str("speech.compute_type", "int8"),
        )
        tab.add("Precision", self.compute_type)

        microphones = [("System default", "")]
        for device in list_input_devices():
            label = device["name"] + (" (default)" if device["default"] else "")
            microphones.append((f"{label}", str(device["index"])))
        self.microphone = _combo(microphones, self.settings_data.get_str("speech.microphone"))
        tab.add("Microphone", self.microphone)

        self.ptt_hotkey = QLineEdit(self.settings_data.get_str("speech.ptt_hotkey", "ctrl+alt+space"))
        tab.add("Push-to-talk key", self.ptt_hotkey, "For example ctrl+alt+space. Takes effect after saving.")

        self.silence_timeout = QSpinBox()
        self.silence_timeout.setRange(400, 6000)
        self.silence_timeout.setSingleStep(100)
        self.silence_timeout.setSuffix(" ms")
        self.silence_timeout.setValue(self.settings_data.get_int("speech.silence_timeout_ms", 1400))
        tab.add("Stop listening after", self.silence_timeout, "Silence that ends an utterance automatically.")

        self.tts_engine = _combo(
            [
                ("Windows SAPI voice only", "sapi"),
                ("Persian Piper + Windows voice (automatic language routing)", "piper"),
                ("Downloaded Piper voice only", "piper_only"),
            ],
            self.settings_data.get_str("tts.engine", "sapi"),
        )
        tab.add(
            "Speech engine",
            self.tts_engine,
            "Language-matched output: Persian replies use the selected Piper voice (Amir); English replies use the selected Windows voice. Microphone language depends on the selected Whisper checkpoint.",
        )

        self.sapi_voice = _combo([("(loading voices…)", "")], self.settings_data.get_str("tts.sapi_voice"))
        tab.add("Windows voice", self.sapi_voice)
        piper_voices = discovery.discover_piper_voices(self.settings_data)
        piper_choices = [("(no Piper voices installed)", "")]
        for stem in sorted(piper_voices):
            piper_choices.append((stem, stem))
        self.piper_voice = _combo(piper_choices, self.settings_data.get_str("tts.piper_voice"))
        tab.add("Piper voice", self.piper_voice)

        self.tts_rate = QSlider(Qt.Orientation.Horizontal)
        self.tts_rate.setRange(-10, 10)
        self.tts_rate.setValue(self.settings_data.get_int("tts.rate", 0))
        tab.add("Speaking rate", self.tts_rate)

        self.tts_volume = QSlider(Qt.Orientation.Horizontal)
        self.tts_volume.setRange(0, 100)
        self.tts_volume.setValue(self.settings_data.get_int("tts.volume", 100))
        tab.add("Speaking volume", self.tts_volume)

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        test = QPushButton("Test voice")
        test.clicked.connect(self._test_voice)
        windows_voices = QPushButton("Windows voice settings")
        windows_voices.setObjectName("Quiet")
        windows_voices.clicked.connect(lambda: open_windows_settings("speech"))
        get_voices = QPushButton("More voices")
        get_voices.setObjectName("Quiet")
        get_voices.clicked.connect(lambda: self.tabs.setCurrentIndex(getattr(self, "_install_tab_index", 0)))
        row_layout.addWidget(test)
        row_layout.addWidget(windows_voices)
        row_layout.addWidget(get_voices)
        row_layout.addStretch(1)
        tab.add("", row)

        self.speech_note = tab.note(
            "INPUT LANGUAGE: ENGLISH ONLY. Typed chat can be English or Persian; Friday replies in the typed message's language and uses the matching installed voice."
        )
        return tab.widget()

    def _load_voices(self) -> None:
        def work() -> Any:
            return self.speech.voices()

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self.speech_note.setText(f"Voices could not be listed: {result}")
                self.sapi_voice.clear()
                self.sapi_voice.addItem("(unavailable)", "")
                return
            sapi = [voice for voice in result if voice.engine == "sapi"]
            piper = [voice for voice in result if voice.engine == "piper"]
            current = self.settings_data.get_str("tts.sapi_voice")
            self.sapi_voice.clear()
            if not sapi:
                self.sapi_voice.addItem("(no SAPI voices installed)", "")
            for voice in sapi:
                label = voice.name if not voice.language else f"{voice.name} — {voice.language}"
                self.sapi_voice.addItem(label, voice.id)
            index = self.sapi_voice.findData(current)
            if index >= 0:
                self.sapi_voice.setCurrentIndex(index)
            piper_exe = discovery.find_piper_executable(self.settings_data)
            piper_status = (
                "Piper Python engine ready."
                if discovery.has_piper_runtime()
                else (
                    f"Legacy Piper engine found ({piper_exe.name})."
                    if piper_exe is not None
                    else "Piper engine missing — install it from Install Needed."
                )
            )
            self.speech_note.setText(
                f"INPUT: ENGLISH ONLY. Typed chat: English or Persian. OUTPUT: language-matched. "
                f"{len(sapi)} Windows voice(s), {len(piper)} Piper voice(s). {piper_status}"
            )

        self._async.run(work, done)

    def _test_voice(self) -> None:
        engine = self.tts_engine.currentData()
        voice_id = self.sapi_voice.currentData() or ""
        if engine in {"piper", "piper_only"}:
            selected = self.piper_voice.currentData()
            if not selected:
                self._on_message("No Piper voice is installed yet — use Install Needed.")
                return
            voice_id = f"piper:{selected}"
        # Test the currently selected voice without changing live settings.
        # The user may still press Cancel after trying a voice.
        def work() -> Any:
            return self.speech.test_voice(voice_id)

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self._on_message(f"Voice test failed: {result}")
            elif not result:
                detail = str(getattr(self.speech, "last_error", "") or "Unknown speech-engine error.")
                self._on_message(f"Voice test failed: {detail}")
            else:
                self._on_message("Voice test played.")

        self._async.run(work, done)

    # ------------------------------------------------------------------- Wake
    def _wake_tab(self) -> QWidget:
        tab = _Tab()
        self.wake_enabled = QCheckBox("Listen for the wake word (off by default)")
        self.wake_enabled.setChecked(self.settings_data.get_bool("wake.enabled", False))
        tab.add("Wake word", self.wake_enabled, "The microphone indicator is always visible while listening.")

        self.wake_status_label = QLabel("Checking…")
        self.wake_status_label.setObjectName("Hint")
        self.wake_status_label.setWordWrap(True)
        tab.add("Engine", self.wake_status_label)

        self.wake_model = _combo([("(no model installed)", "")], self.settings_data.get_str("wake.model"))
        tab.add("Model", self.wake_model)

        self.wake_threshold = QSlider(Qt.Orientation.Horizontal)
        self.wake_threshold.setRange(20, 95)
        self.wake_threshold.setValue(int(self.settings_data.get_float("wake.threshold", 0.55) * 100))
        tab.add("Sensitivity", self.wake_threshold, "Lower triggers more easily; higher is stricter.")

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        import_button = QPushButton("Import model…")
        import_button.clicked.connect(self._import_wake_model)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_wake)
        row_layout.addWidget(import_button)
        row_layout.addWidget(refresh)
        row_layout.addStretch(1)
        tab.add("", row)

        tab.note(
            "Friday uses offline openWakeWord detection. Import your Friday.onnx model here, "
            "then install 'OpenWakeWord ONNX feature models' once from Downloads. After both "
            "are ready, enable Listen for the wake word and save."
        )
        self._refresh_wake()
        return tab.widget()

    def _refresh_wake(self) -> None:
        status = wake_status(self.settings_data)
        parts = []
        if status["engine_available"]:
            parts.append("Engine installed (openWakeWord).")
        else:
            parts.append(f"Engine missing: {status['engine_error']}")
        if status["installed"]:
            parts.append(f"Model: {Path(status['model_path']).name}")
        elif status.get("selected"):
            parts.append(
                f"Selected model '{status['selected']}' is missing. "
                "Choose an installed model or import one."
            )
        else:
            parts.append("No wake-word model installed.")
        parts.append(
            "ONNX feature files ready."
            if status.get("features_available")
            else "ONNX feature files missing — install them from Downloads."
        )
        self.wake_status_label.setText(" ".join(parts))
        self.wake_model.clear()
        selected = str(status.get("selected") or "")
        models = status.get("models") or {}
        # Keep a stale saved selection visible and selected. Otherwise opening
        # Settings silently switches it to the first model found on this PC.
        if selected and selected not in models:
            self.wake_model.addItem(f"{selected} (missing)", selected)
        if not models:
            self.wake_model.addItem("(no model installed)", "")
        for name in sorted(models):
            self.wake_model.addItem(name, name)
        index = self.wake_model.findData(selected)
        if index >= 0:
            self.wake_model.setCurrentIndex(index)

    def _import_wake_model(self) -> None:
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "Choose a wake-word model", "", "ONNX model (*.onnx)"
        )
        if not chosen:
            return
        source = Path(chosen)
        target_dir = paths.ensure_dir(self.settings_data.assets_dir() / "wakeword")
        target_name = "Friday.onnx" if source.stem.lower().startswith("friday") else source.name
        target = target_dir / target_name
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            QMessageBox.warning(self, "Import failed", f"Could not copy the model: {exc}")
            return
        self.settings_data.set("wake.model", target.stem, save=True)
        self._refresh_wake()
        self._on_message(
            f"Imported {source.name}. Enable the wake word after checking that the engine is installed."
        )

    # -------------------------------------------------------------- Downloads
    def _downloads_tab(self) -> QWidget:
        self.downloads_view = DownloadsView(
            self.manager,
            self.settings_data,
            on_message=self._on_message,
            on_changed=self._on_saved,
        )
        return self.downloads_view

    # -------------------------------------------------------------- Monitoring
    def _monitor_tab(self) -> QWidget:
        tab = _Tab()
        self.monitor_interval = QSpinBox()
        self.monitor_interval.setRange(1000, 10000)
        self.monitor_interval.setSingleStep(500)
        self.monitor_interval.setSuffix(" ms")
        self.monitor_interval.setValue(self.settings_data.get_int("monitor.interval_ms", 2000))
        tab.add("Refresh interval", self.monitor_interval)

        self.gpu_interval = QSpinBox()
        self.gpu_interval.setRange(1500, 15000)
        self.gpu_interval.setSingleStep(500)
        self.gpu_interval.setSuffix(" ms")
        self.gpu_interval.setValue(self.settings_data.get_int("monitor.gpu_interval_ms", 3000))
        tab.add("GPU refresh interval", self.gpu_interval, "GPU counters are heavier than CPU and RAM.")

        self.alerts_enabled = QCheckBox("Show and speak threshold alerts")
        self.alerts_enabled.setChecked(self.settings_data.get_bool("monitor.alerts_enabled", True))
        tab.add("Alerts", self.alerts_enabled)

        self.battery_low = self._spin(5, 50, self.settings_data.get_int("monitor.battery_low", 20), "%")
        tab.add("Low battery at", self.battery_low)
        self.battery_critical = self._spin(2, 30, self.settings_data.get_int("monitor.battery_critical", 10), "%")
        tab.add("Critical battery at", self.battery_critical)
        self.cpu_high = self._spin(30, 100, self.settings_data.get_int("monitor.cpu_high", 90), "%")
        tab.add("High CPU at", self.cpu_high)
        self.ram_high = self._spin(30, 100, self.settings_data.get_int("monitor.ram_high", 90), "%")
        tab.add("High RAM at", self.ram_high)
        self.sustained = self._spin(10, 600, self.settings_data.get_int("monitor.sustained_seconds", 60), " s")
        tab.add("Sustained for", self.sustained, "How long a condition must hold before it alerts.")
        self.disk_low = self._spin(1, 30, self.settings_data.get_int("monitor.disk_low_percent", 10), "%")
        tab.add("Low disk at", self.disk_low, "Free space percentage.")
        self.cooldown = self._spin(30, 7200, self.settings_data.get_int("monitor.alert_cooldown_seconds", 900), " s")
        tab.add("Cooldown", self.cooldown, "No alert kind repeats inside this window.")

        self.check_internet = QCheckBox("Watch the internet connection")
        self.check_internet.setChecked(self.settings_data.get_bool("monitor.check_internet", True))
        tab.add("", self.check_internet)
        tab.note(
            "Temperature is never guessed: Friday shows a temperature alert only if a real "
            "sensor reading is available."
        )
        return tab.widget()

    @staticmethod
    def _spin(minimum: int, maximum: int, value: int, suffix: str) -> QSpinBox:
        box = QSpinBox()
        box.setRange(minimum, maximum)
        box.setSuffix(suffix)
        box.setValue(value)
        return box

    # ----------------------------------------------------------------- Devices
    def _devices_tab(self) -> QWidget:
        tab = _Tab()
        for kind, label in (
            ("camera", "Camera"),
            ("microphone", "Microphone"),
            ("location", "Location"),
        ):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            state = QLabel(f"Windows privacy switch: {consent_state(kind)}")
            state.setObjectName("Hint")
            button = QPushButton("Open settings")
            button.setObjectName("Quiet")
            button.clicked.connect(lambda _checked=False, k=kind: open_windows_settings(k))
            layout.addWidget(state, 1)
            layout.addWidget(button)
            tab.add(label, row)

        status_row = QWidget()
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 0, 0, 0)
        self.radio_status = QLabel("Reading adapter state…")
        self.radio_status.setObjectName("Hint")
        self.radio_status.setWordWrap(True)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_radios)
        status_layout.addWidget(self.radio_status, 1)
        status_layout.addWidget(refresh)
        tab.add("Radios", status_row)

        tab.note(
            "Windows does not allow a normal application to switch an individual camera or "
            "microphone device on and off; that is a privacy permission. Wi-Fi and Bluetooth "
            "changes are attempted for real, verified afterwards, and Windows may require "
            "administrator approval — Friday will say so rather than pretend it worked."
        )
        self._refresh_radios()
        return tab.widget()

    def _refresh_radios(self) -> None:
        from ..actions import radios

        def work() -> Any:
            return radios.wifi_state(), radios.bluetooth_state()

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self.radio_status.setText(f"Adapter state unavailable: {result}")
                return
            wifi, bluetooth = result
            wifi_text = f"Wi-Fi: {wifi['status']}" if wifi else "Wi-Fi: no wireless adapter"
            bt_text = f"Bluetooth: {bluetooth['status']}" if bluetooth else "Bluetooth: no radio found"
            self.radio_status.setText(f"{wifi_text} · {bt_text}")

        self._async.run(work, done)

    # ----------------------------------------------------------------- Privacy
    def _privacy_tab(self) -> QWidget:
        tab = _Tab()
        browser = QTextBrowser()
        browser.setMinimumHeight(260)
        rows = describe_actions()
        lines = [
            "<p style='color:#8b9aa7'>Everything Friday can do is on this list. Nothing else "
            "runs, and no shell command or URL is ever produced by a language model.</p>",
            "<ul style='line-height:150%'>",
        ]
        for row in rows:
            marker = " <span style='color:#e3b341'>(asks first)</span>" if row["sensitive"] else ""
            lines.append(
                f"<li><b style='color:#3ddc97'>{row['name']}</b> — {row['summary']}{marker}</li>"
            )
        lines.append("</ul>")
        browser.setHtml("".join(lines))
        tab.add_wide(browser)

        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        logs = QPushButton("Open log folder")
        logs.setObjectName("Quiet")
        logs.clicked.connect(lambda: self._open_path(paths.log_dir()))
        data = QPushButton("Open asset folder")
        data.setObjectName("Quiet")
        data.clicked.connect(lambda: self._open_path(self.settings_data.assets_dir()))
        layout.addWidget(logs)
        layout.addWidget(data)
        layout.addStretch(1)
        tab.add("", row)

        tab.note(
            "Speech recognition, text to speech and system monitoring all run locally. "
            "Cloud answers are off until you enable them and acknowledge the consent checkbox. "
            "Screenshots are only saved to your own folder — never uploaded."
        )
        return tab.widget()

    # ------------------------------------------------------------------- About
    def _about_tab(self) -> QWidget:
        tab = _Tab()
        import platform
        import sys

        info = QTextBrowser()
        info.setMinimumHeight(240)
        info.setHtml(
            f"""
            <h2 style="color:#3ddc97;letter-spacing:3px;">F.R.I.D.A.Y.</h2>
            <p style="color:#8b9aa7;">Version {__version__} — a local-first Windows assistant.</p>
            <table cellpadding="4">
              <tr><td style="color:#8b9aa7;">Python</td><td>{sys.version.split()[0]}</td></tr>
              <tr><td style="color:#8b9aa7;">Windows</td><td>{platform.platform()}</td></tr>
              <tr><td style="color:#8b9aa7;">Settings</td><td>{paths.config_file()}</td></tr>
              <tr><td style="color:#8b9aa7;">Personality</td><td>{paths.personality_file()}</td></tr>
              <tr><td style="color:#8b9aa7;">Assets</td><td>{self.settings_data.assets_dir()}</td></tr>
              <tr><td style="color:#8b9aa7;">Logs</td><td>{paths.log_dir()}</td></tr>
            </table>
            <p style="color:#8b9aa7;">Third-party components: faster-whisper (MIT), CTranslate2 (MIT),
            PySide6 (LGPL-3.0), psutil (BSD-3), sounddevice (MIT), numpy (BSD-3), pywin32 (PSF),
            Piper piper-tts 1.9.0 (GPL-3.0-or-later), openWakeWord (Apache-2.0).
            Speech models and voices are downloaded separately and keep their own licences.</p>
            """
        )
        tab.add_wide(info)
        licenses = QPushButton("Save third-party notices")
        licenses.setObjectName("Quiet")
        licenses.clicked.connect(self._save_licenses)
        tab.add("", licenses)
        return tab.widget()

    def _save_licenses(self) -> None:
        target, _filter = QFileDialog.getSaveFileName(
            self, "Save notices", str(Path.home() / "friday-third-party-notices.txt"), "Text (*.txt)"
        )
        if not target:
            return
        try:
            text = (paths.install_dir() / "THIRD-PARTY-LICENSES.md").read_text(encoding="utf-8")
        except OSError:
            text = "See THIRD-PARTY-LICENSES.md in the Friday project folder."
        try:
            Path(target).write_text(text, encoding="utf-8")
            self._on_message(f"Saved notices to {target}.")
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", str(exc))

    # ------------------------------------------------------------------ shared
    def _open_path(self, target: Path) -> None:
        try:
            if target.is_dir():
                os.startfile(str(target))  # noqa: S606
            elif target.is_file():
                os.startfile(str(target))  # noqa: S606
            else:
                QMessageBox.information(self, "Not found", f"{target} does not exist yet.")
        except OSError as exc:
            QMessageBox.warning(self, "Could not open", str(exc))

    # -------------------------------------------------------------------- save
    def _save(self) -> None:
        settings = self.settings_data
        settings.set("app.minimize_to_tray", self.minimize_to_tray.isChecked())
        settings.set("app.start_minimised", self.start_minimised.isChecked())
        settings.set("tts.speak_on_startup", self.speak_on_startup.isChecked())
        settings.set("tts.speak_replies", self.speak_replies.isChecked())
        settings.set("ui.show_waveform", self.show_waveform.isChecked())
        settings.set("assistant.reply_language", self.language.currentData())
        settings.set("speech.input_language", "en")
        settings.set("speech.language", "en")  # legacy setting is pinned to English
        settings.set("speech.stt_model_id", self.stt_model.currentData() or "")
        settings.set("speech.stt_model_path", self.stt_path.text().strip())
        settings.set("speech.compute_type", self.compute_type.currentData())
        settings.set("speech.microphone", self.microphone.currentData())
        settings.set("speech.ptt_hotkey", self.ptt_hotkey.text().strip() or "ctrl+alt+space")
        settings.set("speech.silence_timeout_ms", self.silence_timeout.value())
        settings.set("tts.engine", self.tts_engine.currentData())
        # Do not erase the saved SAPI voice while the asynchronous voice list is loading.
        selected_sapi_voice = self.sapi_voice.currentData()
        if selected_sapi_voice:
            settings.set("tts.sapi_voice", selected_sapi_voice)
        settings.set("tts.piper_voice", self.piper_voice.currentData() or "")
        settings.set("tts.rate", self.tts_rate.value())
        settings.set("tts.volume", self.tts_volume.value())
        settings.set("wake.enabled", self.wake_enabled.isChecked())
        settings.set("wake.model", self.wake_model.currentData() or "")
        settings.set("wake.threshold", round(self.wake_threshold.value() / 100.0, 2))
        settings.set("ai.provider", self.provider.currentData())
        settings.set("ai.ollama_url", self.ollama_url.text().strip() or "http://127.0.0.1:11434")
        settings.set("ai.ollama_model", self.ollama_model.currentData() or "")
        settings.set("ai.cloud_endpoint", self.cloud_endpoint.text().strip())
        settings.set("ai.cloud_model", self.cloud_model.text().strip())
        settings.set("ai.cloud_consent", self.cloud_consent.isChecked())
        settings.set("ai.temperature", round(self.temperature.value() / 10.0, 1))
        settings.set("monitor.interval_ms", self.monitor_interval.value())
        settings.set("monitor.gpu_interval_ms", self.gpu_interval.value())
        settings.set("monitor.alerts_enabled", self.alerts_enabled.isChecked())
        settings.set("monitor.battery_low", self.battery_low.value())
        settings.set("monitor.battery_critical", self.battery_critical.value())
        settings.set("monitor.cpu_high", self.cpu_high.value())
        settings.set("monitor.ram_high", self.ram_high.value())
        settings.set("monitor.sustained_seconds", self.sustained.value())
        settings.set("monitor.disk_low_percent", self.disk_low.value())
        settings.set("monitor.alert_cooldown_seconds", self.cooldown.value())
        settings.set("monitor.check_internet", self.check_internet.isChecked())

        key = self.cloud_key.text().strip()
        if key:
            try:
                self.credentials.set(API_KEY_NAME, key)
                self.cloud_key.clear()
                self.cloud_key.setPlaceholderText("A key is already stored")
                self._on_message("API key encrypted and stored.")
            except Exception as exc:  # CredentialError
                QMessageBox.warning(
                    self,
                    "Key not stored",
                    f"Windows could not protect the key, so it was not saved:\n{exc}",
                )

        if not self._save_persona_profile():
            QMessageBox.warning(self, "Personality not saved", "Friday's personality profile could not be written. Check the user profile folder permissions.")
            return

        if not settings.save():
            QMessageBox.warning(self, "Settings not saved", settings.last_error or "Unknown error.")
            return

        ok, message = autostart.set_enabled(self.start_with_windows.isChecked())
        if not ok:
            QMessageBox.warning(self, "Startup entry", message)

        self._on_saved()
        self.accept()
