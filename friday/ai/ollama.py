"""Ollama client (local models over HTTP, standard library only)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class AIError(RuntimeError):
    """A provider failure with a short message fit for speaking aloud."""


class OllamaClient:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: float = 60.0) -> None:
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        self.timeout = timeout

    def _post(self, path: str, payload: dict, timeout: float | None = None) -> dict:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        return self._open(request, timeout)

    def _get(self, path: str, timeout: float | None = None) -> dict:
        request = urllib.request.Request(
            f"{self.base_url}{path}", headers={"Accept": "application/json"}
        )
        return self._open(request, timeout)

    def _open(self, request: urllib.request.Request, timeout: float | None) -> dict:
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise AIError(f"Ollama returned HTTP {exc.code}: {detail or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise AIError(
                "Ollama is not reachable. Start it, or check the address in Settings."
            ) from exc
        except (TimeoutError, OSError) as exc:
            raise AIError("Ollama did not answer in time.") from exc
        try:
            parsed = json.loads(body)
        except ValueError as exc:
            raise AIError("Ollama returned a response that was not JSON.") from exc
        if not isinstance(parsed, dict):
            raise AIError("Ollama returned an unexpected response.")
        return parsed

    # ------------------------------------------------------------------ api
    def is_available(self) -> bool:
        try:
            self._get("/api/tags", timeout=4)
            return True
        except AIError:
            return False

    def models(self) -> list[str]:
        data = self._get("/api/tags", timeout=8)
        rows = data.get("models")
        names: list[str] = []
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    name = str(row.get("name") or row.get("model") or "").strip()
                    if name:
                        names.append(name)
        return sorted(set(names))

    def chat(
        self,
        messages: list[dict],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 400,
    ) -> str:
        if not model:
            raise AIError("No local model is selected. Pick one in Settings, AI Provider.")
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": float(temperature),
                "num_predict": int(max_tokens),
            },
        }
        data = self._post("/api/chat", payload)
        message = data.get("message")
        if isinstance(message, dict):
            content = str(message.get("content") or "").strip()
            if content:
                return content
        raise AIError("Ollama sent an empty reply.")
