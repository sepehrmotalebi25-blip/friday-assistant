"""AI providers: local Ollama and OpenAI-compatible cloud APIs."""
from __future__ import annotations

from .ollama import AIError, OllamaClient
from .openai_compat import CloudClient
from .router import API_KEY_NAME, AIRouter

__all__ = ["AIError", "OllamaClient", "CloudClient", "AIRouter", "API_KEY_NAME"]
