"""Gemini text generation on the current ``google.genai`` SDK.

The older ``google.generativeai`` package is deprecated and is not in requirements.txt.
Several modules were written against its calling style::

    genai.configure(api_key=key)
    model = genai.GenerativeModel("gemini-2.5-flash", system_instruction="...")
    text = model.generate_content(prompt).text

This module keeps that style, so those modules only change their import line, and sends
the request through ``google.genai``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_api_key: str | None = None

# Tests replace this with a factory that returns a fake client.
_client_factory: Callable[[str], Any] | None = None


def configure(api_key: str) -> None:
    """Set the API key used by every ``GenerativeModel``."""
    global _api_key
    _api_key = api_key


def _make_client(api_key: str) -> Any:
    if _client_factory is not None:
        return _client_factory(api_key)
    from google import genai

    return genai.Client(api_key=api_key)


class GenerateContentResponse:
    """Wraps an SDK response so ``.text`` fails loudly instead of returning ``None``."""

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    @property
    def text(self) -> str:
        text = getattr(self._raw, "text", None)
        if text is None:
            raise ValueError("Gemini returned no text (the response was empty or blocked).")
        return text

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class GenerativeModel:
    def __init__(
        self,
        model_name: str,
        system_instruction: str | None = None,
        generation_config: dict[str, Any] | None = None,
    ) -> None:
        self.model_name = model_name
        self._system_instruction = system_instruction
        self._generation_config = dict(generation_config or {})

    def generate_content(
        self, contents: Any, generation_config: dict[str, Any] | None = None
    ) -> GenerateContentResponse:
        if not _api_key:
            raise RuntimeError("Gemini API key is not set. Call configure(api_key=...) first.")

        config: dict[str, Any] = {**self._generation_config, **(generation_config or {})}
        if self._system_instruction is not None:
            config["system_instruction"] = self._system_instruction

        client = _make_client(_api_key)
        raw = client.models.generate_content(
            model=self.model_name,
            contents=contents,
            config=config or None,
        )
        return GenerateContentResponse(raw)
