"""Helpers for validating Ollama models before pipeline runs."""

from __future__ import annotations

import logging

import requests

from app.config import DEFAULT_LLM_MODEL, OLLAMA_URL

logger = logging.getLogger(__name__)

PREFERRED_FALLBACKS = (
    "llama3:8b",
    "llama3",
    "deepseek-r1:14b",
    "qwen3:14b",
    "gemma3:4b",
)


def list_ollama_models() -> list[str]:
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=10)
        resp.raise_for_status()
        return [m["name"] for m in resp.json().get("models", [])]
    except Exception as exc:
        logger.warning("Could not list Ollama models: %s", exc)
        return []


def resolve_ollama_model(requested: str | None) -> str:
    """
    Return an installed Ollama model name.
    Raises ValueError if Ollama is unreachable or no models are installed.
    """
    models = list_ollama_models()
    if not models:
        raise ValueError(
            "Ollama has no models loaded. Run: ollama pull llama3:8b "
            f"(server: {OLLAMA_URL})"
        )

    if requested:
        if requested in models:
            return requested
        base = requested.split(":")[0]
        for name in models:
            if name == requested or name.startswith(f"{base}:"):
                logger.info("Model %s not found; using %s", requested, name)
                return name

    for candidate in PREFERRED_FALLBACKS:
        if candidate in models:
            return candidate
        base = candidate.split(":")[0]
        for name in models:
            if name.startswith(f"{base}:"):
                return name

    return models[0]


def assert_model_available(requested: str) -> str:
    """Validate model or raise a clear HTTP-friendly error message."""
    try:
        return resolve_ollama_model(requested)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
