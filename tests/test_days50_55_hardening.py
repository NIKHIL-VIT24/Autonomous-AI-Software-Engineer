"""Days 50-55 security hardening and performance regression tests."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend import (
    auto_repair,
    dependency_analyzer,
    main,
    project_store,
    security_scanner,
    security_utils,
)


def test_redact_secrets_masks_common_tokens_and_credentials():
    raw = (
        "ghp_1234567890abcdefghijklmnop "
        "AIzaSyD1234567890abcdefghijklmnopqrstuvwxyz "
        "sk-proj-1234567890abcdefghijklmnop "
        "Authorization: Bearer abcdefghijklmnop12345 "
        "password=supersecretvalue"
    )
    redacted = security_utils.redact_secrets(raw)
    assert "ghp_1234567890" not in redacted
    assert "AIzaSyD1234567890" not in redacted
    assert "sk-proj-1234567890" not in redacted
    assert "abcdefghijklmnop12345" not in redacted
    assert "supersecretvalue" not in redacted
    assert "[REDACTED]" in redacted


def test_safe_log_error_redacts_secrets_from_stdout(capsys):
    security_utils.safe_log_error("test-ctx", RuntimeError("leak ghp_1234567890abcdefghijklmnop"))
    out = capsys.readouterr().out
    assert "ghp_1234567890" not in out
    assert "[REDACTED]" in out
    assert "RuntimeError" in out


def test_rate_limiter_enforces_limit_and_returns_429_middleware(monkeypatch):
    security_utils.api_rate_limiter.reset()
    allowed_1, _ = security_utils.api_rate_limiter.check("unit", "127.0.0.1", limit=2)
    allowed_2, _ = security_utils.api_rate_limiter.check("unit", "127.0.0.1", limit=2)
    allowed_3, retry_after = security_utils.api_rate_limiter.check("unit", "127.0.0.1", limit=2)
    assert allowed_1 and allowed_2
    assert not allowed_3 and retry_after >= 1

    security_utils.api_rate_limiter.reset()
    monkeypatch.setenv("DEVPILOT_RATE_LIMIT_PER_MINUTE", "1")
    client = TestClient(main.app)
    first = client.post("/task", json={"task": ""})
    assert first.status_code == 422
    second = client.post("/task", json={"task": ""})
    assert second.status_code == 429
    assert int(second.headers["Retry-After"]) >= 1
    security_utils.api_rate_limiter.reset()


def test_security_headers_and_no_store_on_status_endpoints():
    client = TestClient(main.app)
    health = client.get("/health")
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert health.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in health.headers["Permissions-Policy"]

    assert client.get("/ai/status").headers["Cache-Control"] == "no-store"
    assert client.get("/ready").headers["Cache-Control"] == "no-store"


def test_cors_does_not_use_wildcards():
    cors_mw = [m for m in main.app.user_middleware if "CORS" in m.cls.__name__]
    assert len(cors_mw) == 1
    opts = cors_mw[0].kwargs
    assert "*" not in opts["allow_methods"]
    assert "*" not in opts["allow_headers"]
    assert "*" not in opts["allow_origins"]


def test_dependency_analyzer_rejects_disallowed_urls_and_caches_stdlib():
    with pytest.raises(ValueError, match="Disallowed"):
        dependency_analyzer.fetch_json("http://pypi.org/pypi/requests/json")
    with pytest.raises(ValueError, match="Disallowed"):
        dependency_analyzer.fetch_json("https://evil.example.com/data.json")

    first = dependency_analyzer.get_standard_library_modules()
    second = dependency_analyzer.get_standard_library_modules()
    assert first is second
    assert "json" in first


def test_security_scanner_skips_oversized_files_cleanly(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    proj = projects_root / "big_proj_1234abcd"
    proj.mkdir(parents=True)
    (proj / "small.py").write_text("x = 1\n", encoding="utf-8")
    (proj / "huge.js").write_text("a" * (security_scanner.MAX_SCAN_FILE_BYTES + 10), encoding="utf-8")

    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(security_scanner, "GENERATED_PROJECTS_DIR", projects_root)

    res = asyncio.run(security_scanner.security_scan(security_scanner.SecurityScanRequest(project_id="1234abcd")))
    assert res["files_skipped_oversized"] == 1
    assert res["total_issues"] == 0


def test_auto_repair_prepare_uses_asyncio_to_thread(monkeypatch):
    called = []

    async def fake_to_thread(func, *args, **kwargs):
        called.append(func)
        return {"status": "preview_ready", "repair_id": "a" * 32, "changes": []}

    monkeypatch.setattr(auto_repair.asyncio, "to_thread", fake_to_thread)
    res = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(project_id="1234abcd", return_code=1)
        )
    )
    assert res["status"] == "preview_ready"
    assert called == [auto_repair.create_repair_preview]
