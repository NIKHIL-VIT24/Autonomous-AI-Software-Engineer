"""Shared security utilities: secret redaction, safe logging, and rate limiting."""

from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from typing import Any


_SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password)\s*[:=]\s*[^\s,;\"']{6,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
)


def redact_secrets(value: Any) -> str:
    """Return a string representation with common secrets and tokens redacted."""
    text = str(value)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(
            lambda m: f"{m.group(1)}[REDACTED]" if m.lastindex == 1 and m.group(1).lower().startswith("bearer") else "[REDACTED]",
            text,
        )
    return text


def safe_log_error(context: str, exc: BaseException) -> None:
    """Log an error summary without stack traces or unredacted secrets."""
    summary = redact_secrets(exc)[:300]
    print(f"[ERROR] {context}: {type(exc).__name__}: {summary}", flush=True)


def safe_error_detail(message: str, exc: BaseException | None = None) -> str:
    """Return a client-safe error detail without raw exception secrets or stack dumps."""
    if exc is None:
        return redact_secrets(message)[:300]
    return f"{message} ({type(exc).__name__})"


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by (group, client)."""

    def __init__(self, *, default_limit: int = 60, window_seconds: int = 60) -> None:
        self._default_limit = default_limit
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def _effective_limit(self, limit: int | None) -> int:
        if limit is not None:
            return limit
        raw = os.getenv("DEVPILOT_RATE_LIMIT_PER_MINUTE", str(self._default_limit)).strip()
        try:
            parsed = int(raw)
            if 1 <= parsed <= 10_000:
                return parsed
        except ValueError:
            pass
        return self._default_limit

    def check(self, group: str, client_id: str, *, limit: int | None = None) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        max_hits = self._effective_limit(limit)
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (group, client_id or "unknown")
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_hits:
                retry_after = max(1, int(self._window_seconds - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


api_rate_limiter = SlidingWindowRateLimiter(default_limit=60, window_seconds=60)
