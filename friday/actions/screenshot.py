"""Screen capture written as a PNG with no third-party imaging library.

The capture uses GDI (available in every Windows session) and the file is
encoded with :mod:`zlib`, so screenshots work from a background thread without
touching the GUI toolkit. Nothing is uploaded anywhere.
"""
from __future__ import annotations

import ctypes
import os
import struct
import time
import zlib
from ctypes import wintypes
from pathlib import Path

from .base import ActionResult

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_SRCCOPY = 0x00CC0020
_DIB_RGB_COLORS = 0
_BI_RGB = 0


class CaptureError(RuntimeError):
    pass


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _make_dpi_aware() -> None:
    """Ask for per-monitor v2 awareness on this thread so capture is unscaled."""
    try:
        user32 = ctypes.windll.user32
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:  # pragma: no cover - older Windows builds
        pass


def capture_rgb() -> tuple[bytearray, int, int]:
    """Capture the whole virtual desktop as packed RGB rows."""
    if not hasattr(ctypes, "windll"):
        raise CaptureError("Screen capture is only available on Windows.")
    _make_dpi_aware()
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    width = int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
    height = int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
    origin_x = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
    origin_y = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
    if width <= 0 or height <= 0:
        raise CaptureError("Windows reported an empty desktop size.")

    screen_dc = user32.GetDC(0)
    if not screen_dc:
        raise CaptureError("GetDC failed.")
    memory_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    if not memory_dc or not bitmap:
        user32.ReleaseDC(0, screen_dc)
        raise CaptureError("Could not create a compatible bitmap.")

    try:
        gdi32.SelectObject(memory_dc, bitmap)
        if not gdi32.BitBlt(
            memory_dc, 0, 0, width, height, screen_dc, origin_x, origin_y, _SRCCOPY
        ):
            raise CaptureError("BitBlt failed.")

        info = _BITMAPINFO()
        header = info.bmiHeader
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # top-down
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = _BI_RGB

        stride = width * 4
        buffer = (ctypes.c_ubyte * (stride * height))()
        copied = gdi32.GetDIBits(
            memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), _DIB_RGB_COLORS
        )
        if copied == 0:
            raise CaptureError("GetDIBits failed.")

        raw = bytes(buffer)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(0, screen_dc)

    rgb = bytearray(width * height * 3)
    for row in range(height):
        start = row * stride
        line = raw[start : start + stride]
        offset = row * width * 3
        rgb[offset + 0 : offset + width * 3 : 3] = line[2::4]
        rgb[offset + 1 : offset + width * 3 : 3] = line[1::4]
        rgb[offset + 2 : offset + width * 3 : 3] = line[0::4]
    return rgb, width, height


def encode_png(rgb: bytearray, width: int, height: int) -> bytes:
    """Minimal, valid 8-bit RGB PNG encoder."""
    stride = width * 3
    rows = bytearray()
    for row in range(height):
        rows.append(0)  # filter type 0 (None)
        rows.extend(rgb[row * stride : (row + 1) * stride])

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + chunk(b"IEND", b"")
    )


def capture_to_file(directory: Path | None = None) -> Path:
    rgb, width, height = capture_rgb()
    png = encode_png(rgb, width, height)
    target_dir = Path(directory) if directory else _default_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path = target_dir / f"friday-screenshot-{stamp}.png"
    counter = 1
    while path.exists():
        path = target_dir / f"friday-screenshot-{stamp}-{counter}.png"
        counter += 1
    path.write_bytes(png)
    return path


def _default_dir() -> Path:
    from .. import paths

    return paths.default_screenshot_dir()


def action_capture(directory: Path | None = None) -> ActionResult:
    try:
        path = capture_to_file(directory)
    except (CaptureError, OSError) as exc:
        return ActionResult.failure("screenshot_failed", detail=f"Screenshot failed: {exc}")
    folder = str(path.parent)
    return ActionResult(
        ok=True,
        speech_key="screenshot_saved",
        detail=f"Screenshot saved: {path}",
        speech_fields={"path": str(path), "folder": folder},
        data={"path": str(path)},
    )
