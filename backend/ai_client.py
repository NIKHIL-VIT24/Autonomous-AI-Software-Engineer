"""Centralized, lazily initialized Google Gemini AI client service.

All backend modules should call this service rather than creating their own
``genai.Client`` instances at import time. Lazy initialization ensures routes
that do not use Gemini (such as GitHub authentication and repository listing)
remain available even when ``GEMINI_API_KEY`` is not configured.
"""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types


BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

DEFAULT_MODEL_NAME = "gemini-3.5-flash-lite"
DEFAULT_TIMEOUT_MS = 120_000
DEFAULT_RETRY_ATTEMPTS = 5
DEFAULT_RETRY_INITIAL_DELAY = 1.5
RETRY_HTTP_STATUS_CODES = [408, 429, 500, 502, 503, 504]

_client_lock = threading.Lock()
_cached_client: genai.Client | None = None
_cached_api_key: str | None = None


class AIConfigurationError(RuntimeError):
    """Raised when the Gemini AI provider is not properly configured."""


def _load_env_if_needed() -> None:
    if not os.getenv("GEMINI_API_KEY"):
        load_dotenv(ENV_FILE, override=False)


def get_api_key() -> str:
    """Return the configured Gemini API key or raise ``AIConfigurationError``."""
    _load_env_if_needed()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise AIConfigurationError(
            "GEMINI_API_KEY is not configured. Set it in your .env file to use AI features."
        )
    return api_key


def is_configured() -> bool:
    """Return whether a non-empty Gemini API key is currently configured."""
    _load_env_if_needed()
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def get_model_name() -> str:
    """Return the configured Gemini model name from ``GEMINI_MODEL``."""
    model_name = os.getenv("GEMINI_MODEL", DEFAULT_MODEL_NAME).strip()
    return model_name or DEFAULT_MODEL_NAME


def _get_timeout_ms() -> int:
    raw = os.getenv("GEMINI_TIMEOUT_MS", str(DEFAULT_TIMEOUT_MS)).strip()
    try:
        value = int(raw)
        if 1_000 <= value <= 300_000:
            return value
    except ValueError:
        pass
    return DEFAULT_TIMEOUT_MS


def _get_retry_attempts() -> int:
    raw = os.getenv("GEMINI_RETRY_ATTEMPTS", str(DEFAULT_RETRY_ATTEMPTS)).strip()
    try:
        value = int(raw)
        if 1 <= value <= 10:
            return value
    except ValueError:
        pass
    return DEFAULT_RETRY_ATTEMPTS


def _build_client(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(
                initial_delay=DEFAULT_RETRY_INITIAL_DELAY,
                attempts=_get_retry_attempts(),
                http_status_codes=RETRY_HTTP_STATUS_CODES,
            ),
            timeout=_get_timeout_ms(),
        ),
    )


def get_client() -> genai.Client:
    """Return a lazily initialized, cached ``genai.Client`` instance."""
    global _cached_client, _cached_api_key
    api_key = get_api_key()
    with _client_lock:
        if _cached_client is None or _cached_api_key != api_key:
            _cached_client = _build_client(api_key)
            _cached_api_key = api_key
        return _cached_client


def reset_client() -> None:
    """Clear the cached client instance (useful for tests and config reloads)."""
    global _cached_client, _cached_api_key
    with _client_lock:
        _cached_client = None
        _cached_api_key = None


def generate_content(
    *,
    contents: Any,
    model: str | None = None,
    config: types.GenerateContentConfig | None = None,
) -> Any:
    """Synchronously invoke Gemini ``generate_content`` via the shared client."""
    client = get_client()
    return client.models.generate_content(
        model=model or get_model_name(),
        contents=contents,
        config=config,
    )


async def generate_content_async(
    *,
    contents: Any,
    model: str | None = None,
    config: types.GenerateContentConfig | None = None,
) -> Any:
    """Run Gemini ``generate_content`` in a worker thread to avoid blocking async loops."""
    return await asyncio.to_thread(
        generate_content,
        contents=contents,
        model=model,
        config=config,
    )


def get_status() -> dict[str, Any]:
    """Return safe, non-secret configuration metadata for the AI provider."""
    return {
        "provider": "google-gemini",
        "configured": is_configured(),
        "model": get_model_name(),
        "timeout_ms": _get_timeout_ms(),
        "retry_attempts": _get_retry_attempts(),
    }
