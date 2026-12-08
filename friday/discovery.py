"""Find models that already exist on this machine before offering a download.

Search order:
1. Friday's own asset folder (downloaded components land here).
2. Any custom asset folders the user configured.
3. Optionally, development-time locations that happen to exist on the
   developer's machine (never required by a released build).
4. The Hugging Face cache, including ``snapshots`` with symlinked blobs.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Iterable

from . import paths

WHISPER_REQUIRED = ("model.bin", "config.json")
WHISPER_OPTIONAL = ("tokenizer.json", "vocabulary.txt", "preprocessor_config.json")

#: Developer-only locations. They are used only when they exist.
DEV_MODEL_HINTS = (
    Path(r"C:\friday\friday\models"),
    Path(r"C:\friday\models"),
)


def _is_whisper_dir(path: Path) -> bool:
    try:
        return all((path / name).is_file() for name in WHISPER_REQUIRED)
    except OSError:
        return False


def hf_cache_root() -> Path | None:
    candidates = []
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        candidates.append(Path(hf_home) / "hub")
    hub_cache = os.environ.get("HUGGINGFACE_HUB_CACHE")
    if hub_cache:
        candidates.append(Path(hub_cache))
    candidates.append(Path.home() / ".cache" / "huggingface" / "hub")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(Path(local_appdata) / "huggingface" / "hub")
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None


def hf_repo_dir(model_id: str) -> Path | None:
    root = hf_cache_root()
    if root is None:
        return None
    folder = root / f"models--Systran--faster-whisper-{model_id.replace('/', '--')}"
    return folder if folder.is_dir() else None


def hf_snapshot(model_id: str) -> Path | None:
    repo = hf_repo_dir(model_id)
    if repo is None:
        return None
    snapshots = repo / "snapshots"
    try:
        candidates = sorted(
            (path for path in snapshots.iterdir() if path.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return None
    for candidate in candidates:
        if _is_whisper_dir(candidate):
            return candidate
    return None


def _names(model_id: str) -> list[str]:
    base = model_id.strip("/").replace("/", "--")
    return [base, f"faster-whisper-{base}", f"faster-whisper-{base.replace('.', '-')}"]


def _dev_dirs(model_id: str, settings) -> list[Path]:
    if settings is not None and not settings.get_bool("paths.extra_search_dev_paths", True):
        return []
    out: list[Path] = []
    for hint in DEV_MODEL_HINTS:
        for name in _names(model_id):
            candidate = hint / name
            if candidate.is_dir():
                out.append(candidate)
    return out


def search_roots(settings) -> list[Path]:
    """All directories that may contain downloaded assets, in priority order."""
    roots: list[Path] = []
    if settings is not None:
        roots.append(settings.assets_dir())
        roots.extend(settings.custom_model_dirs())
    else:
        roots.append(paths.default_assets_dir())
    next_to_app = paths.install_dir() / "models"
    roots.append(next_to_app)
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = str(root).lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return unique


def candidate_paths(model_id: str, settings) -> list[Path]:
    candidates: list[Path] = []
    for root in search_roots(settings):
        for name in _names(model_id):
            candidates.append(root / "stt" / name)
            candidates.append(root / name)
            candidates.append(root / "models" / name)
    candidates.extend(_dev_dirs(model_id, settings))
    snapshot = hf_snapshot(model_id)
    if snapshot is not None:
        candidates.append(snapshot)
    return candidates


def find_whisper_model(model_id: str, settings) -> Path | None:
    for candidate in candidate_paths(model_id, settings):
        if _is_whisper_dir(candidate):
            return candidate
    return None


def is_english_only(model_id: str) -> bool:
    """Return True for Whisper checkpoints explicitly marked English-only."""
    value = (model_id or "").strip().lower()
    if value.startswith("faster-whisper-"):
        value = value[len("faster-whisper-"):]
    return value.endswith(".en")


def pick_whisper_model(settings, language: str = "auto") -> tuple[str, Path | None, str]:
    """Resolve the configured Whisper checkpoint, English-only or multilingual."""
    configured_path = ""
    configured_id = "small.en"
    if settings is not None:
        configured_path = settings.get_str("speech.stt_model_path").strip()
        configured_id = settings.get_str("speech.stt_model_id", "small.en") or "small.en"

    if configured_path:
        folder = Path(configured_path)
        if _is_whisper_dir(folder):
            model_id = folder.name.replace("faster-whisper-", "")
            return model_id, folder, ""
        bad_folder = f"The configured model folder has no model.bin/config.json: {folder}. "
    else:
        bad_folder = ""

    path = find_whisper_model(configured_id, settings)
    if path is not None:
        return configured_id, path, bad_folder.strip()
    return configured_id, None, (
        f"{bad_folder}The selected Whisper checkpoint '{configured_id}' was not found. "
        "Install it from Settings → Downloads or choose another installed checkpoint."
    ).strip()


def discover_whisper_models(settings) -> dict[str, Path]:
    """Discover installed English-only and multilingual Whisper checkpoints."""
    found: dict[str, Path] = {}
    for model_id in ("tiny.en", "base.en", "small.en", "tiny", "base", "small"):
        path = find_whisper_model(model_id, settings)
        if path is not None:
            found[model_id] = path

    stt_root = _asset_stt_dir(settings)
    if stt_root is not None and stt_root.is_dir():
        try:
            for entry in stt_root.iterdir():
                if entry.is_dir() and _is_whisper_dir(entry):
                    model_id = entry.name.replace("faster-whisper-", "")
                    found.setdefault(model_id, entry)
        except OSError:
            pass
    return found


def _asset_stt_dir(settings) -> Path | None:
    if settings is None:
        return paths.stt_dir()
    try:
        return settings.assets_dir() / "stt"
    except Exception:  # pragma: no cover
        return None


def find_openwakeword_feature_dir(settings=None) -> Path | None:
    """Find both ONNX feature models in Friday assets or the active package.

    Prefer assets downloaded by Friday. If they are absent, reuse the feature
    files installed with openWakeWord (including PyInstaller-collected package
    resources). A directory is valid only when both required files exist.
    """
    roots: list[Path] = []
    if settings is not None:
        try:
            roots.append(settings.assets_dir() / "wakeword" / "features")
        except Exception:  # pragma: no cover - settings may be unavailable
            pass

    # PyInstaller keeps collected package data under _MEIPASS, even when
    # Python modules live inside its PYZ archive.
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        roots.append(Path(frozen_root) / "openwakeword" / "resources" / "models")

    try:
        import openwakeword
        package_file = getattr(openwakeword, "__file__", None)
        if package_file:
            roots.append(Path(package_file).resolve().parent / "resources" / "models")
    except Exception:  # pragma: no cover - engine availability is checked separately
        pass

    required = ("melspectrogram.onnx", "embedding_model.onnx")
    for folder in roots:
        try:
            if all((folder / name).is_file() for name in required):
                return folder.resolve()
        except OSError:
            continue
    return None


def discover_wake_models(settings) -> dict[str, Path]:
    """Wake-word ``.onnx`` models available to the engine."""
    roots: list[Path] = []
    if settings is not None:
        roots.append(settings.assets_dir() / "wakeword")
    roots.append(paths.wakeword_dir())
    found: dict[str, Path] = {}
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for entry in root.iterdir():
                if entry.is_file() and entry.suffix.lower() in {".onnx", ".tflite"}:
                    found.setdefault(entry.stem, entry)
        except OSError:
            continue
    return found


def find_ollama_executable() -> Path | None:
    """Locate ollama.exe even when the installer has not updated PATH yet."""
    located = shutil.which("ollama.exe") or shutil.which("ollama")
    if located:
        return Path(located)
    candidates: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            candidates.append(Path(base) / "Ollama" / "ollama.exe")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def has_piper_runtime() -> bool:
    """Return whether the bundled/installed Piper Python API is importable."""
    try:
        from importlib.util import find_spec
        return find_spec("piper_tts") is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def find_piper_executable(settings) -> Path | None:
    """Find Piper in the active Python environment, then Friday's asset folders."""
    candidates: list[Path] = []
    if settings is not None:
        configured = paths.expand_path(settings.get_str("tts.piper_executable"))
        if configured is not None:
            candidates.append(configured)

    # pip-installed Piper exposes piper.exe beside python.exe in a Windows venv.
    interpreter_dir = Path(sys.executable).resolve().parent
    candidates.extend((interpreter_dir / "piper.exe", interpreter_dir / "Scripts" / "piper.exe"))
    located = shutil.which("piper.exe") or shutil.which("piper")
    if located:
        candidates.append(Path(located))

    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:
            continue

    roots: list[Path] = []
    if settings is not None:
        roots.append(settings.assets_dir())
    roots.append(paths.default_assets_dir())
    for root in roots:
        for relative in ("piper/piper.exe", "engines/piper/piper.exe", "engines/piper/piper/piper.exe"):
            candidate = root / relative
            if candidate.is_file():
                return candidate.resolve()
        try:
            for candidate in root.glob("**/piper.exe"):
                if candidate.is_file():
                    return candidate.resolve()
        except OSError:
            continue
    return None


def discover_piper_voices(settings) -> dict[str, tuple[Path, Path | None]]:
    """Piper voices as ``name -> (onnx, json)``."""
    roots: list[Path] = []
    if settings is not None:
        roots.append(settings.assets_dir() / "tts")
    roots.append(paths.tts_dir())
    found: dict[str, tuple[Path, Path | None]] = {}
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for entry in root.rglob("*.onnx"):
                config = entry.with_suffix(entry.suffix + ".json")
                found.setdefault(entry.stem, (entry, config if config.is_file() else None))
        except OSError:
            continue
    return found


def summarize(settings) -> dict[str, object]:
    """Everything the settings dialog needs to know about installed assets."""
    whisper = discover_whisper_models(settings)
    return {
        "assets_dir": str(settings.assets_dir()) if settings is not None else str(paths.default_assets_dir()),
        "hf_cache": str(hf_cache_root() or ""),
        "whisper": {key: str(value) for key, value in whisper.items()},
        "wake": {key: str(value) for key, value in discover_wake_models(settings).items()},
        "piper": str(find_piper_executable(settings) or ""),
        "piper_voices": {key: str(value[0]) for key, value in discover_piper_voices(settings).items()},
    }


def flatten(paths_in: Iterable[Path]) -> list[str]:  # pragma: no cover - convenience
    return [str(path) for path in paths_in]
