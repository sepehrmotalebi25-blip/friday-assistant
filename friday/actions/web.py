"""Opening Google searches and the approved Windows settings pages.

Only two kinds of URL are ever opened: a Google search built from a quoted
query, and one of the ``ms-settings:`` pages in this allowlist. Model output is
never turned into a URL.
"""
from __future__ import annotations

import os
import subprocess
import urllib.parse
import webbrowser

from .base import ActionResult, ActionRejected

MAX_QUERY = 200

SETTINGS_PAGES: dict[str, tuple[str, str]] = {
    "wifi": ("ms-settings:network-wifi", "Wi-Fi"),
    "bluetooth": ("ms-settings:bluetooth", "Bluetooth"),
    "camera": ("ms-settings:privacy-webcam", "camera"),
    "microphone": ("ms-settings:privacy-microphone", "microphone"),
    "location": ("ms-settings:privacy-location", "location"),
    "display": ("ms-settings:display", "display"),
    "sound": ("ms-settings:sound", "sound"),
    "speech": ("ms-settings:speech", "speech"),
    "apps": ("ms-settings:appsfeatures", "installed apps"),
    "privacy": ("ms-settings:privacy", "privacy"),
    "about": ("ms-settings:about", "about"),
    "network": ("ms-settings:network", "network"),
}


def google_search_url(query: str) -> str:
    cleaned = (query or "").strip()
    if not cleaned:
        raise ActionRejected("A search query is required.")
    if len(cleaned) > MAX_QUERY:
        cleaned = cleaned[:MAX_QUERY]
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(cleaned)


def action_search(query: str) -> ActionResult:
    url = google_search_url(query)
    try:
        opened = webbrowser.open(url, new=2)
    except Exception as exc:  # noqa: BLE001 - webbrowser backends vary
        return ActionResult.failure("unsupported", detail=f"Could not open a browser: {exc}")
    if not opened:
        try:
            os.startfile(url)  # type: ignore[attr-defined]
        except OSError as exc:
            return ActionResult.failure("unsupported", detail=f"Could not open a browser: {exc}")
    return ActionResult.success(
        "search_opening",
        detail=f"Opened Google search for: {query.strip()}",
        query=query.strip(),
    )


def open_settings(page: str) -> bool:
    entry = SETTINGS_PAGES.get(page)
    if entry is None:
        raise ActionRejected(f"Unknown settings page: {page}")
    uri, _label = entry
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
        return True
    except (OSError, AttributeError):
        try:
            subprocess.run(
                ["cmd", "/c", "start", "", uri],
                capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            return True
        except OSError:
            return False


def action_settings(page: str) -> ActionResult:
    entry = SETTINGS_PAGES.get(page)
    if entry is None:
        raise ActionRejected(f"Unknown settings page: {page}")
    _uri, label = entry
    if not open_settings(page):
        return ActionResult.failure(
            "unsupported", detail=f"Windows settings page {page} could not be opened."
        )
    return ActionResult.success(
        "settings_opened", detail=f"Opened Windows settings: {label}", page=label
    )
