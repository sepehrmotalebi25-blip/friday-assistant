# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller definition for F.R.I.D.A.Y. (one-folder build).

Build with:  build\\build_exe.bat
Output:     dist\\Friday\\Friday.exe

The spec bundles the application and its Python dependencies only. Speech
models, voice packs and AI models are never included - they are downloaded from
Settings at the user's request.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "friday" / "personality.json"), "."),
    (str(ROOT / "friday" / "speech" / "tts_worker.ps1"), "speech"),
    (str(ROOT / "README.md"), "."),
    (str(ROOT / "THIRD-PARTY-LICENSES.md"), "."),
]

# CTranslate2 (the Whisper backend) ships native libraries and data files.
datas += collect_data_files("faster_whisper")
datas += collect_data_files("ctranslate2")
scipy_datas, scipy_binaries, scipy_hiddenimports = collect_all("scipy")
wake_datas, wake_binaries, wake_hiddenimports = collect_all("openwakeword")

datas += scipy_datas + wake_datas

binaries = (
    collect_dynamic_libs("ctranslate2")
    + collect_dynamic_libs("onnxruntime")
    + scipy_binaries
    + wake_binaries
)

hiddenimports = [
    "sounddevice",
    "numpy",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "psutil",
    "win32com",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "openwakeword",
    "openwakeword.model",
    "scipy",
    "scipy.signal",
]
hiddenimports += scipy_hiddenimports
hiddenimports += wake_hiddenimports
hiddenimports += collect_submodules("faster_whisper")
hiddenimports += collect_submodules("openwakeword")

# Bundle Piper's Python API, phonemizer data and native dependencies.
piper_datas, piper_binaries, piper_hiddenimports = collect_all("piper_tts")
datas += piper_datas
binaries += piper_binaries
hiddenimports += piper_hiddenimports
hiddenimports += collect_submodules("piper_tts")

a = Analysis(  # noqa: F821 - provided by PyInstaller
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pandas", "PySide6.QtWebEngineCore"],
    noarchive=False,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Friday",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=None,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Friday",
)
