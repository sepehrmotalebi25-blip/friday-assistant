"""OpenAI-compatible cloud chat client.

The API key is read from DPAPI-protected storage and only ever sent to the
endpoint the user configured. Nothing is transmitted unless cloud answers were
explicitly enabled.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .ollama import AIError


class CloudClient:
    def __init__(
        self,
        endpoint: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
    ) -> None:
        self.endpoint = (endpoint or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key or ""
        self.model = model or ""
        self.timeout = timeout

    def _url(self) -> str:
        if self.endpoint.endswith("/chat/completions"):
            return self.endpoint
        return f"{self.endpoint}/chat/completions"

    def chat(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 400,
    ) -> str:
        if not self.api_key:
            raise AIError("No API key is stored. Add one in Settings, AI Provider.")
        if not self.model:
            raise AIError("No cloud model name is configured.")
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
                "stream": False,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            self._url(),
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            if exc.code in (401, 403):
                raise AIError("The API key was rejected by the provider.") from exc
            raise AIError(f"The provider returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise AIError("The cloud provider is not reachable.") from exc
        except (TimeoutError, OSError) as exc:
            raise AIError("The cloud provider did not answer in time.") from exc

        try:
            parsed = json.loads(body)
        except ValueError as exc:
            raise AIError("The provider returned a response that was not JSON.") from exc
        choices = parsed.get("choices") if isinstance(parsed, dict) else None
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                message = first.get("message")
                if isinstance(message, dict):
                    content = message.get("content")
                    if isinstance(content, str) and content.strip():
                        return content.strip()
                text = first.get("text")
                if isinstance(text, str) and text.strip():
                    return text.strip()
        raise AIError("The provider sent an empty reply.")
