"""Choosing between the local model and a cloud model.

Cloud answers are only produced when the user has switched the provider to
cloud *and* acknowledged that messages leave the machine (``ai.cloud_consent``).
"""
from __future__ import annotations

from typing import Any

from .. import discovery
from .ollama import AIError, OllamaClient
from .openai_compat import CloudClient

API_KEY_NAME = "cloud_api_key"


class AIRouter:
    def __init__(self, settings, credentials, voice) -> None:
        self.settings = settings
        self.credentials = credentials
        self.voice = voice

    # ----------------------------------------------------------------- state
    def provider(self) -> str:
        return (self.settings.get_str("ai.provider", "local") or "local").lower()

    def ollama(self) -> OllamaClient:
        return OllamaClient(
            self.settings.get_str("ai.ollama_url", "http://127.0.0.1:11434"),
            timeout=float(self.settings.get_int("ai.timeout_seconds", 90) or 90),
        )

    def has_api_key(self) -> bool:
        if self.credentials is None:
            return False
        try:
            return bool(self.credentials.get(API_KEY_NAME))
        except Exception:  # pragma: no cover
            return False

    def cloud_allowed(self) -> bool:
        return self.provider() == "cloud" and self.settings.get_bool("ai.cloud_consent", False)

    def status(self) -> dict[str, Any]:
        client = self.ollama()
        available = client.is_available()
        models: list[str] = []
        if available:
            try:
                models = client.models()
            except AIError:
                models = []
        return {
            "provider": self.provider(),
            "ollama_url": client.base_url,
            "ollama_available": available,
            "ollama_models": models,
            "cloud_endpoint": self.settings.get_str("ai.cloud_endpoint"),
            "cloud_model": self.settings.get_str("ai.cloud_model"),
            "cloud_key_present": self.has_api_key(),
            "cloud_consent": self.settings.get_bool("ai.cloud_consent", False),
            "assets": discovery.summarize(self.settings),
        }

    # ------------------------------------------------------------------ chat
    def reply(self, history: list[dict], language: str = "en") -> str:
        messages = self._messages(history, language)
        temperature = self.settings.get_float("ai.temperature", 0.7)
        max_tokens = self.settings.get_int("ai.max_tokens", 400)

        if self.provider() == "cloud":
            if not self.settings.get_bool("ai.cloud_consent", False):
                raise AIError(
                    "Cloud answers are off. Allow them in Settings, Privacy, before anything is sent."
                )
            key = ""
            if self.credentials is not None:
                try:
                    key = self.credentials.get(API_KEY_NAME)
                except Exception as exc:  # pragma: no cover
                    raise AIError(f"The stored API key could not be read: {exc}") from exc
            client = CloudClient(
                self.settings.get_str("ai.cloud_endpoint"),
                key,
                self.settings.get_str("ai.cloud_model"),
            )
            return client.chat(messages, temperature=temperature, max_tokens=max_tokens)

        model = self.settings.get_str("ai.ollama_model")
        if not model:
            models = []
            try:
                models = self.ollama().models()
            except AIError:
                models = []
            if models:
                model = models[0]
                self.settings.set("ai.ollama_model", model, save=True)
        return self.ollama().chat(
            messages, model=model, temperature=temperature, max_tokens=max_tokens
        )

    def _messages(self, history: list[dict], language: str) -> list[dict]:
        system = self.voice.system_prompt(language) if self.voice is not None else ""
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        turns = max(1, self.settings.get_int("ai.history_turns", 8))
        for entry in history[-turns:]:
            role = str(entry.get("role") or "user")
            content = str(entry.get("content") or "").strip()
            if content and role in ("user", "assistant"):
                messages.append({"role": role, "content": content})
        return messages


__all__ = ["AIRouter", "AIError", "API_KEY_NAME"]
