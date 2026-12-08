"""Resumable component downloads with verification and installation.

Every component is described in :mod:`friday.downloads.catalog` with real URLs.
A download is written to a ``.part`` file so an interrupted transfer resumes
with an HTTP range request, then verified (size, and SHA-256 when the catalog
knows it) before it is installed into the asset folder.

Only one transfer runs at a time, duplicate requests are refused, and cancelling
leaves the partial file in place so Retry can pick it up again.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from .. import discovery, logging_setup, paths
from .catalog import COMPONENTS, Component, DownloadFile

log = logging_setup.get("downloads")

CHUNK_SIZE = 64 * 1024
_USER_AGENT = "Friday/1.0 (Windows desktop assistant)"
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:\-/]{1,120}$")


class TaskState:
    IDLE = "idle"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    INSTALLING = "installing"
    DONE = "done"
    ERROR = "error"
    CANCELLED = "cancelled"


class _Cancelled(Exception):
    pass


@dataclass
class Task:
    component: Component
    state: str = TaskState.IDLE
    bytes_done: int = 0
    bytes_total: int = 0
    speed_bps: float = 0.0
    error: str = ""
    detail: str = ""
    current_file: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0
    cancel_event: threading.Event = field(default_factory=threading.Event)

    @property
    def progress(self) -> float:
        if self.state == TaskState.DONE:
            return 1.0
        if self.bytes_total <= 0:
            return 0.0
        return max(0.0, min(1.0, self.bytes_done / self.bytes_total))


def human_size(num_bytes: float | int | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return "unknown"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


class DownloadManager:
    def __init__(self, settings, components: Iterable[Component] | None = None) -> None:
        self.settings = settings
        self._components: dict[str, Component] = {
            component.id: component for component in (components or COMPONENTS)
        }
        self._tasks: dict[str, Task] = {}
        self._lock = threading.RLock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._stopping = threading.Event()
        self._ollama_cache: tuple[float, set[str]] = (0.0, set())
        self._ollama_refreshing = False
        self._installed_cache: dict[str, tuple[float, bool]] = {}

    # -------------------------------------------------------------- helpers
    @property
    def assets_dir(self) -> Path:
        try:
            return self.settings.assets_dir()
        except Exception:  # pragma: no cover
            return paths.default_assets_dir()

    def components(self) -> list[Component]:
        return list(self._components.values())

    def component(self, component_id: str) -> Component:
        component = self._components.get(component_id)
        if component is None:
            raise KeyError(f"Unknown component: {component_id}")
        return component

    def installed_path(self, component: Component) -> Path:
        base = self.assets_dir
        return base / component.install_subdir if component.install_subdir else base

    def _marker(self, component: Component) -> Path | None:
        if not component.marker:
            return None
        return self.installed_path(component) / component.marker

    def is_installed(self, component: Component) -> bool:
        """Cheap-ish installed check, cached briefly because the UI polls it every second."""
        now = time.time()
        cached = self._installed_cache.get(component.id)
        if cached is not None and now - cached[0] < 1.5:
            return cached[1]
        value = self._detect_installed(component)
        self._installed_cache[component.id] = (now, value)
        return value

    def invalidate(self) -> None:
        self._installed_cache.clear()

    def _detect_installed(self, component: Component) -> bool:
        if component.id == "wake.features":
            return discovery.find_openwakeword_feature_dir(self.settings) is not None
        if component.kind == "pip":
            module = str(component.extra.get("module") or "")
            importlib.invalidate_caches()
            try:
                return bool(module) and importlib.util.find_spec(module) is not None
            except (ImportError, ValueError):
                return False
        if component.id == "ai.ollama":
            return discovery.find_ollama_executable() is not None
        if component.kind in ("instructions", "link"):
            return False
        if component.kind == "ollama_model":
            return component.ollama_name in self._ollama_models()
        if component.model_id:
            try:
                if discovery.find_whisper_model(component.model_id, self.settings):
                    return True
            except Exception:  # pragma: no cover
                pass
        if component.id == "tts.engine.piper":
            try:
                if discovery.has_piper_runtime() or discovery.find_piper_executable(self.settings) is not None:
                    return True
            except Exception:  # pragma: no cover
                pass
        marker = self._marker(component)
        return bool(marker and marker.exists())

    def discovered_path(self, component: Component) -> str:
        if component.id == "wake.features":
            found = discovery.find_openwakeword_feature_dir(self.settings)
            return str(found) if found else ""
        if component.kind == "pip":
            module = str(component.extra.get("module") or "")
            try:
                spec = importlib.util.find_spec(module) if module else None
            except (ImportError, ValueError):
                spec = None
            return str(spec.origin or "") if spec is not None and spec.origin else ""
        if component.id == "ai.ollama":
            found = discovery.find_ollama_executable()
            return str(found) if found else ""
        if component.id == "tts.engine.piper":
            if discovery.has_piper_runtime():
                try:
                    spec = importlib.util.find_spec("piper_tts")
                    if spec is not None and spec.origin:
                        return str(spec.origin)
                except (ImportError, ValueError):
                    pass
            found = discovery.find_piper_executable(self.settings)
            if found is not None:
                return str(found)
        if component.model_id:
            try:
                found = discovery.find_whisper_model(component.model_id, self.settings)
                if found:
                    return str(found)
            except Exception:  # pragma: no cover
                pass
        marker = self._marker(component)
        if marker and marker.exists():
            return str(marker.parent)
        return ""

    def _ollama_models(self) -> set[str]:
        """Models known to Ollama. Never blocks: the list is refreshed on a background thread."""
        now = time.time()
        stamp, cached = self._ollama_cache
        if now - stamp >= 60 and not self._ollama_refreshing:
            self._ollama_refreshing = True
            threading.Thread(target=self._refresh_ollama, name="friday-ollama-list", daemon=True).start()
        return cached

    def _refresh_ollama(self) -> None:
        models: set[str] = set()
        try:
            exe = discovery.find_ollama_executable()
            if exe:
                try:
                    result = subprocess.run(
                        [str(exe), "list"],
                        capture_output=True,
                        text=True,
                        timeout=20,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        check=False,
                    )
                    for line in (result.stdout or "").splitlines()[1:]:
                        parts = line.split()
                        if parts:
                            models.add(parts[0].strip())
                except (OSError, subprocess.TimeoutExpired):
                    models = set()
        finally:
            self._ollama_cache = (time.time(), models)
            self._ollama_refreshing = False
            self._installed_cache.clear()

    # --------------------------------------------------------------- worker
    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stopping.clear()
            self._worker = threading.Thread(
                target=self._loop, name="friday-downloads", daemon=True
            )
            self._worker.start()

    def _loop(self) -> None:
        while not self._stopping.is_set():
            try:
                component_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if component_id is None:
                break
            task = self._tasks.get(component_id)
            if task is None:
                continue
            try:
                self._run(task)
            except _Cancelled:
                with self._lock:
                    task.state = TaskState.CANCELLED
                    task.detail = "Cancelled."
                    task.finished_at = time.time()
                log.info("cancelled %s", component_id)
            except Exception as exc:  # noqa: BLE001 - surfaced in the UI
                with self._lock:
                    task.state = TaskState.ERROR
                    task.error = str(exc)
                    task.detail = str(exc)
                    task.finished_at = time.time()
                log.warning("download failed for %s: %s", component_id, exc)

    def start(self, component_id: str) -> tuple[bool, str]:
        component = self.component(component_id)
        if component.kind == "instructions":
            return False, "This component is installed with a command, not a download."
        if component.kind == "link":
            return False, "This component is installed from its official download page."
        with self._lock:
            task = self._tasks.get(component_id)
            if task is not None and task.state in (
                TaskState.QUEUED,
                TaskState.DOWNLOADING,
                TaskState.VERIFYING,
                TaskState.INSTALLING,
            ):
                return False, "Already in progress."
            self._installed_cache.pop(component.id, None)
            if self.is_installed(component):
                return False, "Already installed."
            task = Task(component=component, state=TaskState.QUEUED)
            self._tasks[component_id] = task
        self._ensure_worker()
        self._queue.put(component_id)
        return True, "Queued."

    def cancel(self, component_id: str) -> tuple[bool, str]:
        with self._lock:
            task = self._tasks.get(component_id)
            if task is None:
                return False, "Nothing to cancel."
            if task.state not in (
                TaskState.QUEUED,
                TaskState.DOWNLOADING,
                TaskState.VERIFYING,
                TaskState.INSTALLING,
            ):
                return False, "Not running."
            task.cancel_event.set()
            task.state = TaskState.CANCELLED
            task.detail = "Cancelling..."
        return True, "Cancelling."

    def remove(self, component_id: str) -> tuple[bool, str]:
        component = self.component(component_id)
        if component.kind in ("instructions", "ollama_model", "link"):
            return False, "This component is removed with its own tool."
        if component.kind == "pip":
            return False, "Python packages are removed with 'pip uninstall', not from here."
        if component.kind == "files" and component.install_subdir in ("tts",):
            # Voices share one folder; delete only this voice's own files.
            folder = self.installed_path(component)
            removed = 0
            for file in component.files:
                path = folder / file.filename
                try:
                    if path.is_file():
                        path.unlink()
                        removed += 1
                except OSError as exc:
                    return False, f"Could not remove {path.name}: {exc}"
            with self._lock:
                self._tasks.pop(component_id, None)
            self._clear_stage(component)
            self.invalidate()
            return (True, "Removed.") if removed else (False, "Nothing to remove.")
        target = self.installed_path(component)
        base = self.assets_dir.resolve()
        try:
            resolved = target.resolve()
        except OSError:
            return False, "The component path could not be resolved."
        if resolved == base or base not in resolved.parents:
            return False, "Refusing to delete a folder outside the asset directory."
        if not resolved.exists():
            return False, "Nothing to remove."
        try:
            shutil.rmtree(resolved)
        except OSError as exc:
            return False, f"Could not remove the component: {exc}"
        with self._lock:
            self._tasks.pop(component_id, None)
        self._clear_stage(component)
        self.invalidate()
        return True, "Removed."

    def shutdown(self) -> None:
        self._stopping.set()
        self._queue.put(None)

    # ------------------------------------------------------------ execution
    def _stage_dir(self, component: Component) -> Path:
        return self.assets_dir / "_downloads" / component.id

    def _clear_stage(self, component: Component) -> None:
        stage = self._stage_dir(component)
        base = self.assets_dir.resolve()
        try:
            resolved = stage.resolve()
        except OSError:
            return
        if base in resolved.parents and resolved.exists():
            shutil.rmtree(resolved, ignore_errors=True)

    def _run(self, task: Task) -> None:
        component = task.component
        if component.kind == "ollama_model":
            self._pull_ollama(task)
            return
        if component.kind == "pip":
            self._pip_install(task)
            return
        if not component.files:
            raise RuntimeError("This component has no download files.")

        stage = self._stage_dir(component)
        stage.mkdir(parents=True, exist_ok=True)

        with self._lock:
            task.state = TaskState.DOWNLOADING
            task.started_at = time.time()
            task.bytes_done = 0
            task.bytes_total = sum(f.size or 0 for f in component.files)
            task.error = ""

        downloaded: list[Path] = []
        for file in component.files:
            if task.cancel_event.is_set():
                raise _Cancelled()
            destination = stage / file.filename
            with self._lock:
                task.current_file = file.filename
            try:
                self._download(task, file, destination)
                downloaded.append(destination)
            except _Cancelled:
                raise
            except Exception as exc:
                if file.optional:
                    log.warning("optional file %s failed: %s", file.filename, exc)
                    continue
                raise

        with self._lock:
            task.state = TaskState.VERIFYING
            task.detail = "Verifying integrity..."
        self._verify(component, downloaded)

        with self._lock:
            task.state = TaskState.INSTALLING
            task.detail = "Installing..."
        self._install(component, stage, downloaded)
        self._clear_stage(component)

        with self._lock:
            # Task.progress is derived from state/bytes and is read-only.
            # Setting state to DONE already makes progress report 100%.
            task.state = TaskState.DONE
            task.bytes_done = task.bytes_total or task.bytes_done
            task.speed_bps = 0.0
            task.finished_at = time.time()
            task.detail = f"Installed to {self.installed_path(component)}"
        self.invalidate()
        log.info("installed %s", component.id)

    def _download(self, task: Task, file: DownloadFile, destination: Path) -> None:
        """Try the official host and then mirrors, keeping partials resumable."""
        candidates = (file.url, *file.mirrors)
        failures: list[str] = []
        for index, url in enumerate(candidates):
            if task.cancel_event.is_set():
                raise _Cancelled()
            host = urlparse(url).netloc or url
            with self._lock:
                task.detail = f"Connecting to {host}" if index == 0 else (
                    f"Trying mirror {index}/{len(candidates) - 1}: {host}"
                )
            try:
                self._download_from_url(task, file, destination, url)
                if file.sha256:
                    digest = hashlib.sha256()
                    with open(destination, "rb") as handle:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(chunk)
                    if digest.hexdigest().lower() != file.sha256.lower():
                        destination.unlink(missing_ok=True)
                        destination.with_suffix(destination.suffix + ".part").unlink(missing_ok=True)
                        raise RuntimeError("SHA-256 verification failed for this source; trying another mirror.")
                with self._lock:
                    task.detail = f"Downloaded {file.filename} from {host}."
                if index:
                    log.info("downloaded %s from fallback source %s", file.filename, host)
                return
            except _Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - attempt next configured source
                failures.append(f"{host}: {exc}")
                log.warning("source %s failed for %s: %s", host, file.filename, exc)
                with self._lock:
                    task.detail = f"{host} failed; trying the next source..."
        summary = " | ".join(failures[-4:])
        raise RuntimeError(
            f"All {len(candidates)} download sources failed for {file.filename}. "
            f"Retry resumes any partial download when supported. Details: {summary}"
        )

    def _download_from_url(
        self, task: Task, file: DownloadFile, destination: Path, url: str
    ) -> None:
        part = destination.with_suffix(destination.suffix + ".part")
        destination.parent.mkdir(parents=True, exist_ok=True)
        resume_from = part.stat().st_size if part.exists() else 0
        if file.size and resume_from >= file.size:
            resume_from = 0
            part.unlink(missing_ok=True)

        headers = {"User-Agent": _USER_AGENT, "Accept": "*/*"}
        if resume_from:
            headers["Range"] = f"bytes={resume_from}-"
        request = urllib.request.Request(url, headers=headers)

        timeout = float(self.settings.get_int("downloads.timeout_seconds", 60) or 60)
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and resume_from:
                part.unlink(missing_ok=True)
                raise RuntimeError("The partial file did not match the server; retry.") from exc
            raise RuntimeError(f"HTTP {exc.code} for {file.filename}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error: {exc.reason}") from exc

        with response:
            status = getattr(response, "status", 200)
            length_header = response.headers.get("Content-Length")
            remaining = int(length_header) if length_header and length_header.isdigit() else None
            if resume_from and status != 206:
                resume_from = 0  # server ignored the range request
                mode = "wb"
            else:
                mode = "ab" if resume_from else "wb"

            server_total = (remaining + resume_from) if remaining is not None else None
            expected_total = server_total
            with self._lock:
                if server_total:
                    known_others = sum(
                        f.size or 0
                        for f in task.component.files
                        if f.filename != file.filename
                    )
                    candidate = known_others + server_total
                    task.bytes_total = max(task.bytes_total, candidate)
                task.bytes_done = resume_from + sum(
                    (self._stage_dir(task.component) / other.filename).stat().st_size
                    for other in task.component.files
                    if other.filename != file.filename
                    and (self._stage_dir(task.component) / other.filename).exists()
                )

            last_time = time.time()
            written = resume_from
            last_bytes = written
            with open(part, mode) as handle:
                while True:
                    if task.cancel_event.is_set():
                        raise _Cancelled()
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    handle.write(chunk)
                    written += len(chunk)
                    now = time.time()
                    with self._lock:
                        task.bytes_done += len(chunk)
                        if now - last_time >= 0.5:
                            task.speed_bps = (written - last_bytes) / max(1e-6, now - last_time)
                            last_time = now
                            last_bytes = written

        if file.size and written < file.size:
            raise RuntimeError(
                f"{file.filename} is incomplete ({human_size(written)} of {human_size(file.size)})."
            )
        if expected_total is not None and written != expected_total:
            raise RuntimeError(
                f"{file.filename} was truncated: {human_size(written)} of "
                f"{human_size(expected_total)} arrived. Use Retry to resume."
            )
        part.replace(destination)

    def _verify(self, component: Component, files: list[Path]) -> None:
        for file in component.files:
            if file.optional and not (self._stage_dir(component) / file.filename).exists():
                continue
            path = self._stage_dir(component) / file.filename
            if not path.exists():
                continue
            if file.sha256:
                digest = hashlib.sha256()
                with open(path, "rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest().lower() != file.sha256.lower():
                    raise RuntimeError(
                        f"{file.filename} failed its SHA-256 check; the file was removed."
                    )
            if file.size:
                actual = path.stat().st_size
                if abs(actual - file.size) > max(2048, file.size * 0.02):
                    raise RuntimeError(
                        f"{file.filename} is {human_size(actual)} but "
                        f"{human_size(file.size)} was expected."
                    )

    def _install(self, component: Component, stage: Path, files: list[Path]) -> None:
        target = self.installed_path(component)
        target.mkdir(parents=True, exist_ok=True)

        if component.kind == "zip":
            archive = files[0] if files else None
            if archive is None:
                raise RuntimeError("The archive was not downloaded.")
            with zipfile.ZipFile(archive) as bundle:
                for member in bundle.namelist():
                    destination = (target / member).resolve()
                    if target.resolve() not in destination.parents and destination != target.resolve():
                        raise RuntimeError("The archive contains an unsafe path.")
                bundle.extractall(target)
            return

        if component.kind == "installer":
            if files:
                destination = target / files[0].name
                shutil.move(str(files[0]), str(destination))
            return

        for path in files:
            shutil.move(str(path), str(target / path.name))

    def _pull_ollama(self, task: Task) -> None:
        name = task.component.ollama_name
        if not _MODEL_NAME_RE.fullmatch(name or ""):
            raise RuntimeError("Invalid Ollama model name.")
        found = discovery.find_ollama_executable()
        if not found:
            raise RuntimeError(
                "Ollama is not installed. Install it first, then pull the model."
            )
        exe = str(found)

        with self._lock:
            task.state = TaskState.DOWNLOADING
            task.started_at = time.time()
            task.detail = f"ollama pull {name}"
            task.bytes_total = 0

        process = subprocess.Popen(
            [exe, "pull", name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert process.stdout is not None
        for line in process.stdout:
            if task.cancel_event.is_set():
                process.terminate()
                raise _Cancelled()
            text = line.strip()
            if not text:
                continue
            with self._lock:
                task.detail = text[:200]
            match = re.search(r"(\d{1,3})%", text)
            if match:
                with self._lock:
                    task.bytes_total = 100
                    task.bytes_done = int(match.group(1))
        process.wait()
        if process.returncode != 0:
            raise RuntimeError(f"ollama pull exited with {process.returncode}.")
        self._ollama_cache = (0.0, set())
        self.invalidate()
        with self._lock:
            # Task.progress is derived from state/bytes and is read-only.
            task.state = TaskState.DONE
            task.detail = f"{name} is available to Ollama."
            task.finished_at = time.time()

    # ----------------------------------------------------------------- pip
    @staticmethod
    def python_for_pip() -> str:
        """The interpreter Friday runs in (python.exe rather than pythonw.exe, so output pipes work)."""
        current = Path(sys.executable)
        if current.name.lower() == "pythonw.exe":
            console = current.with_name("python.exe")
            if console.is_file():
                return str(console)
        return str(current)

    @staticmethod
    def can_use_pip() -> tuple[bool, str]:
        if getattr(sys, "frozen", False):
            return False, (
                "This is the packaged build: its Python packages are bundled and cannot be "
                "changed here. Reinstall Friday, or run it from source to use this installer."
            )
        return True, ""

    def _pip_install(self, task: Task) -> None:
        component = task.component
        ok, reason = self.can_use_pip()
        if not ok:
            raise RuntimeError(reason)
        requirement = str(component.extra.get("requirement") or "")
        if not re.fullmatch(r"[A-Za-z0-9._\-]+(?:[<>=!~]=?[A-Za-z0-9.*]+(?:,[<>=!~]=?[A-Za-z0-9.*]+)*)?", requirement):
            raise RuntimeError("Invalid package requirement in the catalogue.")
        python = self.python_for_pip()

        with self._lock:
            task.state = TaskState.DOWNLOADING
            task.started_at = time.time()
            task.bytes_total = 0
            task.bytes_done = 0
            task.error = ""
            task.detail = "Checking pip..."

        def run(args: list[str]) -> tuple[int, list[str]]:
            env = dict(__import__("os").environ)
            env["PYTHONUTF8"] = "1"
            env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
            env["PIP_NO_INPUT"] = "1"
            process = subprocess.Popen(
                [python, *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            lines: list[str] = []
            assert process.stdout is not None
            for raw in process.stdout:
                if task.cancel_event.is_set():
                    process.terminate()
                    raise _Cancelled()
                text = raw.strip()
                if not text:
                    continue
                lines.append(text)
                with self._lock:
                    task.detail = text[:200]
                match = re.search(r"(\d{1,3})%", text)
                if match:
                    with self._lock:
                        task.bytes_total = 100
                        task.bytes_done = min(100, int(match.group(1)))
            process.wait()
            return process.returncode, lines

        code, _lines = run(["-m", "pip", "--version"])
        if code != 0:
            with self._lock:
                task.detail = "pip is missing; bootstrapping it with ensurepip..."
            code, lines = run(["-m", "ensurepip", "--upgrade"])
            if code != 0:
                raise RuntimeError("pip is not available in this Python: " + (lines[-1] if lines else ""))

        with self._lock:
            task.detail = f"pip install {requirement}"
        code, lines = run(["-m", "pip", "install", "--disable-pip-version-check", "--no-input", requirement])
        if code != 0:
            tail = " | ".join(lines[-3:]) if lines else "no output"
            hint = ""
            joined = " ".join(lines).lower()
            if "connection" in joined or "retries exceeded" in joined or "timed out" in joined:
                hint = " Check the internet connection or proxy."
            raise RuntimeError(f"pip exited with code {code}: {tail}.{hint}")

        importlib.invalidate_caches()
        self.invalidate()
        with self._lock:
            task.state = TaskState.DONE
            task.finished_at = time.time()
            task.detail = f"{component.name} installed. It is available immediately."
        log.info("pip installed %s", requirement)

    # -------------------------------------------------------------- readout
    def task(self, component_id: str) -> Task | None:
        with self._lock:
            return self._tasks.get(component_id)

    def snapshot(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for component in self.components():
            with self._lock:
                task = self._tasks.get(component.id)
                state = task.state if task else TaskState.IDLE
                progress = task.progress if task else 0.0
                speed = task.speed_bps if task else 0.0
                detail = task.detail if task else ""
                error = task.error if task else ""
                current_file = task.current_file if task else ""
            installed = self.is_installed(component)
            result.append(
                {
                    "id": component.id,
                    "name": component.name,
                    "description": component.description,
                    "category": component.category,
                    "language": component.language,
                    "kind": component.kind,
                    "size_mb": component.approx_size_mb,
                    "license_note": component.license_note,
                    "homepage": component.homepage,
                    "instructions": component.instructions,
                    "state": TaskState.DONE if installed and state not in (
                        TaskState.DOWNLOADING, TaskState.QUEUED, TaskState.VERIFYING, TaskState.INSTALLING
                    ) else state,
                    "progress": 1.0 if installed else progress,
                    "speed": speed,
                    "speed_text": f"{human_size(speed)}/s" if speed > 0 else "",
                    "detail": detail,
                    "error": error,
                    "current_file": current_file,
                    "installed": installed,
                    "model_id": component.model_id,
                    "ollama_name": component.ollama_name,
                    "path": self.discovered_path(component) if installed else "",
                }
            )
        return result
