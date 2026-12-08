"""Download manager: real transfers against a local HTTP server."""
from __future__ import annotations

import http.server
import hashlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.config import Settings
from friday.downloads.catalog import COMPONENTS, Component, DownloadFile
from friday.downloads.manager import DownloadManager, TaskState, human_size

REQUESTS: list[str] = []


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    payload = b""
    chunk_delay = 0.0
    response_status = 200

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        REQUESTS.append(self.headers.get("Range", ""))
        if self.response_status != 200:
            self.send_error(self.response_status, "simulated source failure")
            return
        start = 0
        header = self.headers.get("Range", "")
        if header.startswith("bytes="):
            try:
                start = int(header.split("=", 1)[1].split("-", 1)[0])
            except ValueError:
                start = 0
        body = self.payload[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(self.payload) - 1}/{len(self.payload)}")
        self.end_headers()
        for offset in range(0, len(body), 16384):
            try:
                self.wfile.write(body[offset : offset + 16384])
            except (BrokenPipeError, ConnectionResetError):
                return
            if self.chunk_delay:
                time.sleep(self.chunk_delay)

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionError, OSError):
            return  # the client cancelling closes the socket mid-transfer

    def log_message(self, *_args) -> None:
        return


class DownloadTests(unittest.TestCase):
    payload = b"FRIDAY-PAYLOAD-" * 500  # 7.5 kB

    def setUp(self) -> None:
        REQUESTS.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.servers = []

    def tearDown(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()
        self.tmp.cleanup()

    # ------------------------------------------------------------- utilities
    def _serve(self, payload: bytes, delay: float = 0.0, status: int = 200) -> str:
        handler = type(
            "Bound", (_Handler,),
            {"payload": payload, "chunk_delay": delay, "response_status": status},
        )
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        self.servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host, port = server.server_address
        return f"http://{host}:{port}/file.bin"

    def _manager(
        self, url: str, size: int | None = None, subdir: str = "test/comp",
        mirrors: tuple[str, ...] = (), sha256: str = "",
    ) -> DownloadManager:
        component = Component(
            id="test.comp",
            name="Test component",
            description="unit test",
            category="stt",
            files=(DownloadFile(url=url, filename="data.bin", size=size, sha256=sha256, mirrors=mirrors),),
            install_subdir=subdir,
            marker="data.bin",
            approx_size_mb=0.01,
        )
        settings = Settings(self.root / "settings.json")
        settings.set("paths.assets_dir", str(self.assets))
        settings.set("downloads.timeout_seconds", 15)
        return DownloadManager(settings, components=[component])

    def _wait(self, manager: DownloadManager, wanted=("done", "error", "cancelled"), timeout: float = 30.0) -> dict:
        deadline = time.time() + timeout
        last: dict = {}
        while time.time() < deadline:
            last = manager.snapshot()[0]
            if last["state"] in wanted:
                return last
            time.sleep(0.05)
        self.fail(f"timed out waiting for {wanted}; last state {last}")

    # ----------------------------------------------------------------- tests
    def test_download_installs_and_cleans_stage(self) -> None:
        manager = self._manager(self._serve(self.payload))
        ok, message = manager.start("test.comp")
        self.assertTrue(ok, message)
        snapshot = self._wait(manager)
        self.assertEqual(snapshot["state"], TaskState.DONE, snapshot)
        self.assertEqual(snapshot["error"], "", snapshot)
        self.assertEqual(snapshot["progress"], 1.0, snapshot)
        target = self.assets / "test/comp/data.bin"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertTrue(snapshot["installed"])
        self.assertFalse((self.assets / "_downloads/test.comp").exists())
        manager.shutdown()

    def test_falls_back_to_mirror_when_primary_returns_http_error(self) -> None:
        primary = self._serve(b"", status=503)
        mirror = self._serve(self.payload)
        manager = self._manager(primary, size=len(self.payload), mirrors=(mirror,))
        self.assertTrue(manager.start("test.comp")[0])
        snapshot = self._wait(manager)
        self.assertEqual(snapshot["state"], TaskState.DONE, snapshot)
        self.assertEqual((self.assets / "test/comp/data.bin").read_bytes(), self.payload)
        manager.shutdown()

    def test_rejects_bad_primary_hash_and_uses_next_mirror(self) -> None:
        primary = self._serve(b"X" * len(self.payload))
        mirror = self._serve(self.payload)
        checksum = hashlib.sha256(self.payload).hexdigest()
        manager = self._manager(
            primary, size=len(self.payload), mirrors=(mirror,), sha256=checksum
        )
        self.assertTrue(manager.start("test.comp")[0])
        snapshot = self._wait(manager)
        self.assertEqual(snapshot["state"], TaskState.DONE, snapshot)
        self.assertEqual((self.assets / "test/comp/data.bin").read_bytes(), self.payload)
        manager.shutdown()

    def test_resume_uses_range_request(self) -> None:
        url = self._serve(self.payload)
        stage = self.assets / "_downloads/test.comp"
        stage.mkdir(parents=True)
        (stage / "data.bin.part").write_bytes(self.payload[:2000])

        manager = self._manager(url)
        self.assertTrue(manager.start("test.comp")[0])
        snapshot = self._wait(manager)
        self.assertEqual(snapshot["state"], TaskState.DONE, snapshot)
        self.assertEqual(snapshot["error"], "", snapshot)
        self.assertEqual(snapshot["progress"], 1.0, snapshot)
        self.assertEqual((self.assets / "test/comp/data.bin").read_bytes(), self.payload)
        self.assertIn("bytes=2000-", REQUESTS)
        manager.shutdown()

    def test_size_mismatch_is_an_error(self) -> None:
        manager = self._manager(self._serve(self.payload), size=len(self.payload) + 50_000)
        self.assertTrue(manager.start("test.comp")[0])
        snapshot = self._wait(manager)
        self.assertEqual(snapshot["state"], TaskState.ERROR, snapshot)
        self.assertIn("incomplete", snapshot["error"].lower())
        self.assertFalse((self.assets / "test/comp/data.bin").exists())
        manager.shutdown()

    def test_duplicate_start_is_refused(self) -> None:
        manager = self._manager(self._serve(b"x" * 400_000, delay=0.01))
        self.assertTrue(manager.start("test.comp")[0])
        ok, message = manager.start("test.comp")
        self.assertFalse(ok)
        self.assertIn("progress", message.lower())
        self._wait(manager)
        manager.shutdown()

    def test_cancel_leaves_a_resumable_partial(self) -> None:
        manager = self._manager(self._serve(b"y" * 900_000, delay=0.01))
        self.assertTrue(manager.start("test.comp")[0])
        deadline = time.time() + 10
        while time.time() < deadline:
            snapshot = manager.snapshot()[0]
            if snapshot["state"] == "downloading" and manager.task("test.comp").bytes_done > 20_000:
                break
            time.sleep(0.02)
        ok, _message = manager.cancel("test.comp")
        self.assertTrue(ok)
        part = self.assets / "_downloads/test.comp/data.bin.part"
        deadline = time.time() + 10
        while time.time() < deadline and not part.exists():
            time.sleep(0.05)
        self.assertTrue(part.exists(), "partial file should be kept for retry")
        state = self._wait(manager, wanted=("cancelled", "error"))
        self.assertEqual(state["state"], TaskState.CANCELLED)
        manager.shutdown()

    def test_remove_refuses_paths_outside_assets(self) -> None:
        manager = self._manager(self._serve(self.payload), subdir="../outside")
        ok, message = manager.remove("test.comp")
        self.assertFalse(ok)
        self.assertIn("outside the asset directory", message)
        manager.shutdown()

    def test_installed_component_cannot_be_started_again(self) -> None:
        manager = self._manager(self._serve(self.payload))
        target = self.assets / "test/comp/data.bin"
        target.parent.mkdir(parents=True)
        target.write_bytes(self.payload)
        ok, message = manager.start("test.comp")
        self.assertFalse(ok)
        self.assertIn("installed", message.lower())
        manager.shutdown()

    def test_remove_deletes_an_installed_component(self) -> None:
        manager = self._manager(self._serve(self.payload))
        target = self.assets / "test/comp/data.bin"
        target.parent.mkdir(parents=True)
        target.write_bytes(self.payload)
        ok, message = manager.remove("test.comp")
        self.assertTrue(ok, message)
        self.assertFalse(target.exists())
        manager.shutdown()

    @unittest.skipIf(shutil.which("ollama") is not None, "Ollama is installed; refusing to pull a model")
    def test_missing_ollama_reports_clearly(self) -> None:
        settings = Settings(self.root / "settings.json")
        settings.set("paths.assets_dir", str(self.assets))
        manager = DownloadManager(settings)
        self.assertTrue(manager.start("ai.model.llama3.2-3b")[0])
        snapshot = None
        deadline = time.time() + 20
        while time.time() < deadline:
            rows = {row["id"]: row for row in manager.snapshot()}
            snapshot = rows["ai.model.llama3.2-3b"]
            if snapshot["state"] == "error":
                break
            time.sleep(0.1)
        self.assertEqual(snapshot["state"], "error")
        self.assertIn("Ollama is not installed", snapshot["error"])
        manager.shutdown()


class CatalogTests(unittest.TestCase):
    def test_catalog_ids_are_unique(self) -> None:
        ids = [component.id for component in COMPONENTS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_microphone_catalog_offers_english_and_multilingual_whisper_models(self) -> None:
        models = {component.model_id for component in COMPONENTS if component.category == "stt"}
        self.assertEqual(models, {"tiny.en", "base.en", "small.en", "tiny", "base", "small"})

    def test_every_download_url_is_https(self) -> None:
        for component in COMPONENTS:
            for file in component.files:
                self.assertTrue(file.url.startswith("https://"), component.id)

    def test_whisper_models_have_fallback_mirrors(self) -> None:
        tiny = next(item for item in COMPONENTS if item.id == "stt.tiny.en")
        model_file = next(item for item in tiny.files if item.filename == "model.bin")
        self.assertIn("hf-mirror.com", model_file.mirrors[0])
        self.assertTrue(any("modelscope.cn/api/v1/models/gpustack/faster-whisper-tiny.en" in url for url in model_file.mirrors))
        self.assertTrue(any("huffingface.co" in url for url in model_file.mirrors))
        self.assertTrue(model_file.sha256)
        for component in COMPONENTS:
            for file in component.files:
                for url in file.mirrors:
                    self.assertTrue(url.startswith("https://"), (component.id, url))

    def test_wake_component_downloads_only_openwakeword_feature_assets(self) -> None:
        # Feature-extraction assets are required by the ONNX engine; they are not
        # a Friday keyword classifier. The classifier remains user-imported.
        wake_components = [component for component in COMPONENTS if component.category == "wake"]
        self.assertEqual(len(wake_components), 1)
        self.assertEqual(wake_components[0].id, "wake.features")
        filenames = {file.filename for file in wake_components[0].files}
        self.assertEqual(filenames, {"melspectrogram.onnx", "embedding_model.onnx"})
        self.assertNotIn("Friday.onnx", filenames)

    def test_human_size(self) -> None:
        self.assertEqual(human_size(0), "unknown")
        self.assertEqual(human_size(512), "512 B")
        self.assertTrue(human_size(1024 * 1024).endswith("MB"))
        self.assertTrue(human_size(3 * 1024**3).endswith("GB"))


if __name__ == "__main__":
    unittest.main()
