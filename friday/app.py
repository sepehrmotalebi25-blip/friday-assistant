"""Application bootstrap: single instance, DPI, services and the event loop."""
from __future__ import annotations

import ctypes
import sys
from typing import Any

from . import logging_setup, paths
from .assistant import Assistant
from .config import Settings
from .credentials import CredentialStore
from .downloads.manager import DownloadManager
from .logging_setup import get as get_logger
from .monitoring.service import MonitorService
from .personality import Voice
from .speech.tts import SpeechEngine

log = get_logger("app")

_mutex_handle: Any = None


def _dpi_awareness() -> None:
    """Per-monitor DPI awareness, so screenshots and layout are not scaled."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:  # pragma: no cover - older Windows
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # pragma: no cover
        pass


def _single_instance() -> bool:
    """False when another Friday already owns the named mutex."""
    global _mutex_handle
    if not hasattr(ctypes, "windll"):
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        _mutex_handle = kernel32.CreateMutexW(None, False, "Local\\FridayAssistant.Instance")
        already = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        return not already
    except Exception:  # pragma: no cover
        return True


def build_services(settings: Settings) -> dict[str, Any]:
    """Create the non-GUI service objects (also used by the tests)."""
    from .ai.router import AIRouter

    voice = Voice()
    credentials = CredentialStore()
    speech = SpeechEngine(settings)
    router = AIRouter(settings, credentials, voice)
    manager = DownloadManager(settings)
    monitor = MonitorService(settings)
    assistant = Assistant(
        settings, voice, speech, router, snapshot_provider=monitor.snapshot
    )
    return {
        "voice": voice,
        "credentials": credentials,
        "speech": speech,
        "router": router,
        "manager": manager,
        "monitor": monitor,
        "assistant": assistant,
    }


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _dpi_awareness()
    if not _single_instance():
        print("Friday is already running. Look for the orb in the system tray.")
        return 0

    logging_setup.setup()
    log.info("starting Friday from %s", paths.install_dir())

    try:
        from PySide6.QtWidgets import QApplication
    except Exception as exc:  # pragma: no cover - missing dependency
        message = (
            "PySide6 is required to run Friday's interface.\n\n"
            f"Import error: {exc}\n\n"
            "Install it with:\n    python -m pip install PySide6\n"
        )
        print(message)
        log.error(message)
        return 2

    from .ui import theme
    from .ui.main_window import MainWindow

    app = QApplication(argv)
    app.setApplicationName("Friday")
    app.setApplicationDisplayName("F.R.I.D.A.Y.")
    app.setOrganizationName("Friday")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(theme.make_icon())
    theme.apply(app)

    settings = Settings()
    if settings.last_error:
        log.warning("settings: %s", settings.last_error)

    services = build_services(settings)
    assistant = services["assistant"]

    window = MainWindow(
        settings,
        assistant,
        services["monitor"],
        services["manager"],
        services["credentials"],
        services["voice"],
        services["router"],
        services["speech"],
    )
    window.attach_monitor()

    services["monitor"].start()
    assistant.warm_up_speech()

    if settings.get_bool("wake.enabled", False):
        ok, message = assistant.enable_wake_word()
        if not ok:
            log.warning("wake word not started: %s", message)
            assistant.on_message("error", message)

    start_minimised = settings.get_bool("app.start_minimised", False) or "--minimised" in argv
    if start_minimised:
        window.hide()
    else:
        window.show()

    status = 0
    try:
        status = int(app.exec())
    finally:
        assistant.shutdown()
        services["monitor"].stop()
        services["manager"].shutdown()
        settings.save()
        log.info("Friday stopped")
    return status


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
