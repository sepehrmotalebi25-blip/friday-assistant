"""Installed application discovery, safe launching and graceful closing.

Windows is asked what is actually installed: Start Menu shortcuts are scanned
on disk for the current user and all users, common executables are looked up on
PATH, and running processes are enumerated through the Win32 API. Nothing is
terminated with ``TerminateProcess`` unless the caller explicitly asks for a
forced close, and protected system processes are refused outright.
"""
from __future__ import annotations

import ctypes
import difflib
import os
import re
import shutil
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from .base import ActionResult, ActionRejected

_WM_CLOSE = 0x0010
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

#: Processes Friday will never close, whatever she is asked.
PROTECTED_EXES = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "winlogon.exe",
        "svchost.exe",
        "dwm.exe",
        "explorer.exe",
        "sihost.exe",
        "taskhostw.exe",
        "ctfmon.exe",
        "fontdrvhost.exe",
        "audiodg.exe",
        "spoolsv.exe",
        "msmpeng.exe",
        "securityhealthservice.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "shellexperiencehost.exe",
        "python.exe",
        "pythonw.exe",
        "py.exe",
    }
)


@dataclass(frozen=True)
class AppEntry:
    key: str
    display: str
    exes: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    shortcuts: tuple[str, ...] = ()
    uri: str = ""  # protocol/URI used when the app has no normal executable (Store apps)


CATALOG: tuple[AppEntry, ...] = (
    AppEntry("notepad", "Notepad", ("notepad.exe",), ("notepad++", "notepad plus", "نوت پد", "نوتپد")),
    AppEntry("calculator", "Calculator", ("calc.exe", "calculator.exe", "CalculatorApp.exe"), ("calc", "ماشین حساب", "ماشینحساب", "کالکولاتور"), uri="calculator:"),
    AppEntry("paint", "Paint", ("mspaint.exe", "paint.exe"), ("mspaint", "نقاشی", "پینت")),
    AppEntry("cmd", "Command Prompt", ("cmd.exe",), ("command prompt", "terminal", "cmd", "خط فرمان", "ترمینال")),
    AppEntry("powershell", "PowerShell", ("powershell.exe", "pwsh.exe"), ("power shell", "پاور شل", "پاورشل")),
    AppEntry("taskmgr", "Task Manager", ("taskmgr.exe",), ("task manager", "تسک منیجر", "مدیر وظایف")),
    AppEntry("control", "Control Panel", ("control.exe",), ("control panel", "پنل کنترل")),
    AppEntry("settings", "Windows Settings", ("SystemSettings.exe",), ("settings app", "windows settings", "تنظیمات ویندوز", "تنظیمات"), uri="ms-settings:"),
    AppEntry("camera", "Camera", ("WindowsCamera.exe",), ("camera app", "دوربین"), uri="microsoft.windows.camera:"),
    AppEntry("explorer", "File Explorer", ("explorer.exe",), ("files", "file manager", "فایل اکسپلورر", "اکسپلورر", "فایل منیجر", "my computer", "this pc")),
    AppEntry("chrome", "Google Chrome", ("chrome.exe",), ("google chrome", "کروم", "گوگل کروم")),
    AppEntry("edge", "Microsoft Edge", ("msedge.exe",), ("edge", "microsoft edge", "اج", "ایج", "مایکروسافت اج")),
    AppEntry("firefox", "Firefox", ("firefox.exe",), ("mozilla firefox", "فایرفاکس")),
    AppEntry("brave", "Brave", ("brave.exe",), ("brave browser",)),
    AppEntry("opera", "Opera", ("opera.exe",), ("اپرا",)),
    AppEntry("word", "Microsoft Word", ("WINWORD.EXE",), ("ms word", "word", "ورد", "مایکروسافت ورد")),
    AppEntry("excel", "Microsoft Excel", ("EXCEL.EXE",), ("ms excel", "excel", "اکسل", "مایکروسافت اکسل")),
    AppEntry("powerpoint", "Microsoft PowerPoint", ("POWERPNT.EXE",), ("powerpoint", "ppt", "پاورپوینت")),
    AppEntry("outlook", "Microsoft Outlook", ("OUTLOOK.EXE",), ("outlook", "اوتلوک")),
    AppEntry("spotify", "Spotify", ("Spotify.exe",), ("اسپاتیفای",)),
    AppEntry("vlc", "VLC media player", ("vlc.exe",), ("vlc player", "وی ال سی")),
    AppEntry("discord", "Discord", ("Discord.exe",), ("دیسکورد",)),
    AppEntry("telegram", "Telegram", ("Telegram.exe",), ("تلگرام",)),
    AppEntry("whatsapp", "WhatsApp", ("WhatsApp.exe",), ("واتساپ", "واتس اپ")),
    AppEntry("steam", "Steam", ("steam.exe",), ("استیم",)),
    AppEntry("code", "Visual Studio Code", ("Code.exe",), ("vs code", "vscode", "visual studio code")),
    AppEntry("zoom", "Zoom", ("Zoom.exe",), ("زوم",)),
    AppEntry("teams", "Microsoft Teams", ("ms-teams.exe", "Teams.exe"), ("teams", "تیمز")),
    AppEntry("slack", "Slack", ("slack.exe",), ("اسلک",)),
    AppEntry("obs", "OBS Studio", ("obs64.exe",), ("obs", "اوبی اس")),
    AppEntry("notion", "Notion", ("Notion.exe",), ("نوشن",)),
    AppEntry("gimp", "GIMP", ("gimp-2.10.exe", "gimp-3.0.exe", "gimp.exe"), ("گیمپ",)),
    AppEntry("7zip", "7-Zip", ("7zFM.exe",), ("7zip", "7 zip", "هفت زیپ")),
    AppEntry("powershell_ise", "PowerShell ISE", ("powershell_ise.exe",), ("powershell ise", "power shell ise")),
)


# ---------------------------------------------------------------- discovery
def _start_menu_dirs() -> list[Path]:
    dirs: list[Path] = []
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    if appdata:
        dirs.append(Path(appdata) / "Microsoft/Windows/Start Menu/Programs")
    if programdata:
        dirs.append(Path(programdata) / "Microsoft/Windows/Start Menu/Programs")
    return [d for d in dirs if d.is_dir()]


_shortcut_cache: dict[str, Path] = {}
_shortcut_cache_time = 0.0
_SHORTCUT_TTL = 120.0


def start_menu_shortcuts(refresh: bool = False) -> dict[str, Path]:
    """Map lowercase shortcut name -> .lnk path (cached for two minutes)."""
    global _shortcut_cache, _shortcut_cache_time
    now = time.time()
    if not refresh and _shortcut_cache and now - _shortcut_cache_time < _SHORTCUT_TTL:
        return _shortcut_cache
    found: dict[str, Path] = {}
    for base in _start_menu_dirs():
        try:
            for lnk in base.rglob("*.lnk"):
                if lnk.name.lower().startswith("uninstall"):
                    continue
                found.setdefault(lnk.stem.strip().lower(), lnk)
        except OSError:
            continue
    _shortcut_cache = found
    _shortcut_cache_time = now
    return found


def _squash(value: str) -> str:
    """Lowercase, drop ZWNJ/hyphens/quotes and collapse spaces for name matching."""
    text = (value or "").replace("\u200c", " ").lower().strip().strip('"')
    text = text.replace("-", " ").replace("_", " ").replace(".exe", "")
    return re.sub(r"\s+", " ", text).strip()


_GENERIC_WORDS = frozenset({
    "microsoft", "windows", "google", "visual", "studio", "media", "player", "manager",
    "control", "panel", "task", "command", "prompt", "file", "files", "app", "browser", "ise", "shell", "power",
})


def _contains_words(haystack: str, needle: str) -> bool:
    """True when ``needle`` occurs in ``haystack`` as whole words."""
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def _entry_names(entry: AppEntry) -> list[str]:
    names = {_squash(entry.key), _squash(entry.display), *(_squash(a) for a in entry.aliases)}
    return sorted((n for n in names if n), key=len, reverse=True)


def resolve(name: str) -> tuple[AppEntry | None, Path | None]:
    """Find an installed application by name. Returns (entry, shortcut).

    Matching is deliberately strict. Short catalogue aliases ("ps", "ise", "obs") used to be
    matched as substrings, so asking for "photoshop" opened PowerShell. Substring matches now
    need whole words and a minimum length, and near-misses from speech recognition
    ("spotifi", "notpad") are handled by a conservative fuzzy match instead.
    """
    query = _squash(name)
    if not query:
        raise ActionRejected("An application name is required.")
    shortcuts = start_menu_shortcuts()
    shortcut_keys = {_squash(stem): stem for stem in shortcuts}

    # 1. exact catalogue name or alias
    for entry in CATALOG:
        if query in _entry_names(entry):
            return entry, _find_shortcut(entry, shortcuts)

    # 2. whole-word containment, longest name first ("google chrome browser" -> Chrome)
    best: tuple[int, AppEntry] | None = None
    for entry in CATALOG:
        for candidate in _entry_names(entry):
            if len(candidate) < 3:
                continue
            reverse_ok = len(query) >= 3 and query not in _GENERIC_WORDS and _contains_words(candidate, query)
            if _contains_words(query, candidate) or reverse_ok:
                if best is None or len(candidate) > best[0]:
                    best = (len(candidate), entry)
    if best is not None:
        return best[1], _find_shortcut(best[1], shortcuts)

    # 3. a Start Menu shortcut that is not in the catalogue
    if query in shortcut_keys:
        return None, shortcuts[shortcut_keys[query]]
    if len(query) >= 3:
        partial = [key for key in shortcut_keys if _contains_words(key, query)]
        if partial:
            key = min(partial, key=len)
            return None, shortcuts[shortcut_keys[key]]

    # 4. conservative fuzzy match for misheard Latin names
    if query.isascii() and len(query) >= 4:
        pool: dict[str, AppEntry] = {}
        for entry in CATALOG:
            for candidate in _entry_names(entry):
                if candidate.isascii() and len(candidate) >= 4:
                    pool[candidate] = entry
        close = difflib.get_close_matches(query, list(pool), n=1, cutoff=0.82)
        if close:
            entry = pool[close[0]]
            return entry, _find_shortcut(entry, shortcuts)
        close = difflib.get_close_matches(query, list(shortcut_keys), n=1, cutoff=0.84)
        if close:
            return None, shortcuts[shortcut_keys[close[0]]]
    return None, None


def _find_shortcut(entry: AppEntry, shortcuts: dict[str, Path]) -> Path | None:
    candidates = [entry.key, entry.display.lower(), *(s.lower() for s in entry.shortcuts)]
    candidates.extend(alias.lower() for alias in entry.aliases)
    squashed = {_squash(stem): path for stem, path in shortcuts.items()}
    for candidate in candidates:
        candidate = _squash(candidate)
        if candidate and candidate in squashed:
            return squashed[candidate]
    for stem, path in squashed.items():
        if any(len(_squash(c)) >= 4 and _contains_words(stem, _squash(c)) for c in candidates if c.isascii()):
            return path
    return None


# ---------------------------------------------------------------- processes
def iter_processes() -> list[tuple[int, str]]:
    """Return ``(pid, exe_name)`` for every process we can inspect."""
    if not hasattr(ctypes, "windll"):
        return []
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    count = 1024
    while True:
        array = (wintypes.DWORD * count)()
        needed = wintypes.DWORD()
        if not psapi.EnumProcesses(array, ctypes.sizeof(array), ctypes.byref(needed)):
            return []
        used = needed.value // ctypes.sizeof(wintypes.DWORD)
        if used < count:
            break
        count *= 2
    result: list[tuple[int, str]] = []
    for index in range(used):
        pid = int(array[index])
        if pid <= 4:
            continue
        name = process_exe_name(pid)
        if name:
            result.append((pid, name))
    return result


def process_exe_name(pid: int) -> str:
    if not hasattr(ctypes, "windll"):
        return ""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).name
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _own_exe_names() -> set[str]:
    names = {Path(sys_executable()).name.lower()}
    names.update({"friday.exe", "friday"})
    return names


def sys_executable() -> str:
    import sys

    return getattr(sys, "executable", "") or ""


def running_processes(name: str) -> tuple[AppEntry | None, list[tuple[int, str]]]:
    entry, _shortcut = resolve(name)
    suffixes: list[str] = []
    if entry is not None:
        suffixes = [exe.lower() for exe in entry.exes]
    else:
        cleaned = name.strip().lower()
        suffixes = [cleaned if cleaned.endswith(".exe") else cleaned + ".exe"]
    if not suffixes:
        return entry, []
    matches = [
        (pid, exe)
        for pid, exe in iter_processes()
        if exe.lower() in suffixes
    ]
    return entry, matches


def _top_level_windows() -> list[tuple[int, int]]:
    if not hasattr(ctypes, "windll"):
        return []
    user32 = ctypes.windll.user32
    windows: list[tuple[int, int]] = []
    prototype = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if user32.IsWindowVisible(hwnd):
            windows.append((int(hwnd), int(pid.value)))
        return True

    user32.EnumWindows(prototype(callback), 0)
    return windows


# ------------------------------------------------------------------ actions
def app_path_lookup(exe: str) -> Path | None:
    """Resolve ``chrome.exe``-style names through the registry's App Paths keys.

    This is how Windows itself finds Chrome, Word, Firefox ... which are usually *not* on
    PATH, so ``shutil.which`` alone fails for them.
    """
    try:
        import winreg  # type: ignore
    except ImportError:
        return None
    name = exe if exe.lower().endswith(".exe") else exe + ".exe"
    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
    views = (0, getattr(winreg, "KEY_WOW64_64KEY", 0), getattr(winreg, "KEY_WOW64_32KEY", 0))
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in views:
            try:
                with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            candidate = Path(os.path.expandvars(str(value).strip().strip('"')))
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    return None


def find_executable(exe: str) -> str | None:
    found = shutil.which(exe)
    if found:
        return found
    registered = app_path_lookup(exe)
    return str(registered) if registered else None


def launch(name: str) -> ActionResult:
    entry, shortcut = resolve(name)
    if entry is None and shortcut is None:
        return ActionResult.failure("unknown_app", detail=f"No application matched {name!r}.", name=name)

    display = entry.display if entry else shortcut.stem
    started_pid = 0
    launched = False
    errors: list[str] = []

    # 1. The Start Menu shortcut is what Windows itself would run.
    if shortcut is not None:
        try:
            os.startfile(str(shortcut))  # noqa: S606 - launching a Start Menu shortcut
            launched = True
        except (OSError, AttributeError) as exc:
            errors.append(f"{shortcut.name}: {exc}")

    # 2. Explorer has no useful shortcut or App Paths entry.
    if not launched and entry is not None and entry.key == "explorer":
        try:
            subprocess.Popen(["explorer.exe"], close_fds=True)
            launched = True
        except OSError as exc:
            errors.append(str(exc))

    # 3. A real executable: PATH first, then the registry's App Paths.
    if not launched:
        for exe in (entry.exes if entry else (name,)):
            candidate = find_executable(exe)
            if not candidate:
                continue
            try:
                process = subprocess.Popen([candidate], close_fds=True)
                started_pid = int(process.pid)
                launched = True
                break
            except OSError as exc:
                errors.append(str(exc))

    # 4. Store apps and Settings are opened through their protocol.
    if not launched and entry is not None and entry.uri:
        try:
            os.startfile(entry.uri)  # noqa: S606 - fixed protocol from the catalogue
            launched = True
        except (OSError, AttributeError) as exc:
            errors.append(f"{entry.uri}: {exc}")

    if not launched:
        return ActionResult.failure(
            "unknown_app",
            detail=f"{display} is not installed or could not be started." + (f" ({errors[0]})" if errors else ""),
            name=display,
        )

    verified = _wait_for_process(entry, display, started_pid, timeout=2.5)
    if verified:
        return ActionResult.success("opening", detail=f"Launched {display}.", name=display)
    return ActionResult(
        ok=True,
        speech_key="opening",
        detail=f"Launch requested for {display}; the process was not visible within a few seconds.",
        speech_fields={"name": display},
        data={"verified": False},
    )


def _wait_for_process(entry: AppEntry | None, display: str, pid: int, timeout: float) -> bool:
    exes = {exe.lower() for exe in entry.exes} if entry else set()
    deadline = time.time() + timeout
    while time.time() < deadline:
        for current_pid, exe in iter_processes():
            if pid and current_pid == pid:
                return True
            if exes and exe.lower() in exes:
                return True
        time.sleep(0.35)
    return False


def _visible_windows_for(pids: set[int]) -> list[tuple[int, int]]:
    return [(hwnd, pid) for hwnd, pid in _top_level_windows() if pid in pids]


def _closed_or_windowless(name: str, pids: set[int]) -> bool:
    """Closed when the process is gone, or only windowless background helpers remain.

    Chrome, Spotify, Discord and others keep background processes after their last window
    closes; waiting for *every* process to exit reported a failed close for a window that
    had in fact closed.
    """
    remaining = {pid for pid, _exe in running_processes(name)[1]}
    if not remaining:
        return True
    return not _visible_windows_for(remaining)


def close(name: str, force: bool = False) -> ActionResult:
    entry, matches = running_processes(name)
    display = entry.display if entry else name
    if not matches:
        return ActionResult.failure("app_not_running", detail=f"{display} is not running.", name=display)

    own = _own_exe_names()
    closable: list[int] = []
    for pid, exe in matches:
        lowered = exe.lower()
        if lowered in PROTECTED_EXES or lowered in own:
            return ActionResult.failure(
                "protected_app",
                detail=f"Refused to close protected process {exe} (pid {pid}).",
                name=display,
            )
        closable.append(pid)

    pids = set(closable)
    windows = _visible_windows_for(pids)
    if not windows and not force:
        # Store apps live inside ApplicationFrameHost, so their window is not owned by the
        # app's own process. Ask politely (no /F) before giving up.
        from . import ps as _ps

        for pid in closable:
            _ps.run_command(["taskkill", "/PID", str(pid)], timeout=8)
        time.sleep(1.0)
        if not running_processes(name)[1]:
            return ActionResult.success("app_closed", detail=f"Closed {display}.", name=display)
        return ActionResult.failure(
            "app_not_running",
            detail=f"{display} is running without a visible window; not closing it automatically.",
            name=display,
        )

    user32 = ctypes.windll.user32
    for hwnd, _pid in windows:
        user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)

    deadline = time.time() + 8.0
    while time.time() < deadline:
        if _closed_or_windowless(name, pids):
            return ActionResult.success("app_closed", detail=f"Closed {display}.", name=display)
        time.sleep(0.4)

    if force:
        kernel32 = ctypes.windll.kernel32
        _PROCESS_TERMINATE = 0x0001
        terminated = 0
        for pid in closable:
            handle = kernel32.OpenProcess(_PROCESS_TERMINATE, False, pid)
            if not handle:
                continue
            try:
                if kernel32.TerminateProcess(handle, 1):
                    terminated += 1
            finally:
                kernel32.CloseHandle(handle)
        time.sleep(0.6)
        if not running_processes(name)[1]:
            return ActionResult.success(
                "app_closed", detail=f"Force closed {display} ({terminated} process(es)).", name=display
            )
        return ActionResult.failure("app_not_running", detail=f"Could not close {display}.", name=display)

    return ActionResult.failure(
        "app_not_running",
        detail=f"{display} ignored the close request. Unsaved work may be blocking it.",
        name=display,
    )


def status(name: str) -> ActionResult:
    entry, matches = running_processes(name)
    display = entry.display if entry else name
    if entry is None and not matches:
        return ActionResult.failure("unknown_app", detail=f"No application matched {name!r}.", name=name)
    if matches:
        return ActionResult(
            ok=True,
            speech_key="app_running",
            detail=f"{display} is running ({len(matches)} process(es)).",
            speech_fields={"name": display},
            data={"running": True, "processes": [exe for _pid, exe in matches]},
        )
    return ActionResult(
        ok=False,
        speech_key="app_not_running",
        detail=f"{display} is not running.",
        speech_fields={"name": display},
        data={"running": False},
    )
