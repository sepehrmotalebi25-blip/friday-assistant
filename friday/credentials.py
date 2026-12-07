"""Secret storage backed by the Windows Data Protection API (DPAPI).

API keys are encrypted per Windows user and written to
``%APPDATA%\\Friday\\credentials.dat``. The plaintext key never touches disk,
never appears in logs and is never sent anywhere except the endpoint the user
configured.

On non-Windows systems (or if DPAPI is unavailable) :class:`CredentialError`
is raised; the caller keeps the value in memory only and tells the user. It
never silently falls back to a plaintext file.
"""
from __future__ import annotations

import base64
import ctypes
import json
import threading
from ctypes import wintypes
from pathlib import Path

from . import paths

_IS_WINDOWS = hasattr(ctypes, "windll")
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_ENTROPY = b"FRIDAY.credentials.v1"


class CredentialError(RuntimeError):
    """Raised when a secret cannot be protected or unprotected."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    return blob, buffer


def _protect(data: bytes) -> bytes:
    if not _IS_WINDOWS:
        raise CredentialError("Windows DPAPI is not available on this platform.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, in_buffer = _blob(data)
    entropy_blob, entropy_buffer = _blob(_ENTROPY)
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "Friday secret",
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    del in_buffer, entropy_buffer
    if not ok:
        raise CredentialError(
            f"CryptProtectData failed (error {kernel32.GetLastError()})."
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _unprotect(data: bytes) -> bytes:
    if not _IS_WINDOWS:
        raise CredentialError("Windows DPAPI is not available on this platform.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, in_buffer = _blob(data)
    entropy_blob, entropy_buffer = _blob(_ENTROPY)
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    del in_buffer, entropy_buffer
    if not ok:
        raise CredentialError(
            f"CryptUnprotectData failed (error {kernel32.GetLastError()})."
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class CredentialStore:
    """Named secrets encrypted with DPAPI for the current Windows user."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else paths.credentials_file()
        self._lock = threading.RLock()
        self._items: dict[str, str] = {}
        self.last_error = ""
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            items = raw.get("items", {})
            if isinstance(items, dict):
                self._items = {str(k): str(v) for k, v in items.items()}
        except FileNotFoundError:
            self._items = {}
        except (OSError, ValueError) as exc:
            self.last_error = f"Could not read stored credentials: {exc}"
            self._items = {}

    def _flush(self) -> None:
        payload = json.dumps(
            {"version": 1, "items": self._items}, indent=2, ensure_ascii=False
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(payload + "\n", encoding="utf-8")
        try:
            # Best effort: restrict the file to the current user only.
            import subprocess

            subprocess.run(
                ["icacls", str(self._path), "/inheritance:r", "/grant:r", f"{_user()}:F"],
                capture_output=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:  # pragma: no cover - hardening only
            pass
        self._path.write_text(payload + "\n", encoding="utf-8")

    def set(self, name: str, value: str) -> None:
        """Encrypt and store ``value``. An empty value removes the entry."""
        with self._lock:
            if not value:
                self.delete(name)
                return
            encrypted = _protect(value.encode("utf-8"))
            self._items[name] = base64.b64encode(encrypted).decode("ascii")
            self._flush()

    def get(self, name: str) -> str:
        with self._lock:
            blob = self._items.get(name, "")
            if not blob:
                return ""
            try:
                return _unprotect(base64.b64decode(blob)).decode("utf-8")
            except (CredentialError, ValueError) as exc:
                self.last_error = str(exc)
                return ""

    def has(self, name: str) -> bool:
        with self._lock:
            return bool(self._items.get(name))

    def delete(self, name: str) -> None:
        with self._lock:
            if name in self._items:
                del self._items[name]
                self._flush()

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._items)


def _user() -> str:
    import getpass

    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover
        return "USER"
