"""Regression tests for CORS preflight handling and unconfigured GitHub 503."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import ai_client, main, security_utils


def test_allowed_cors_origins_pairs_loopback_only(monkeypatch):
    monkeypatch.setenv("DEV_PILOT_FRONTEND_ORIGIN", "http://127.0.0.1:5173/")
    origins = main._allowed_cors_origins()
    assert origins == ["http://127.0.0.1:5173", "http://localhost:5173"]
    assert "*" not in origins

    monkeypatch.setenv("DEV_PILOT_FRONTEND_ORIGIN", "http://localhost:5174")
    assert main._allowed_cors_origins() == ["http://localhost:5174", "http://127.0.0.1:5174"]

    monkeypatch.setenv("DEV_PILOT_FRONTEND_ORIGIN", "https://app.example.com")
    assert main._allowed_cors_origins() == ["https://app.example.com"]


@pytest.mark.parametrize(
    "origin",
    ["http://127.0.0.1:5173", "http://localhost:5173"],
)
@pytest.mark.parametrize(
    "path",
    [
        "/plan",
        "/task",
        "/generate-project",
        "/review-project",
        "/project-health",
        "/orchestrate/runs",
    ],
)
def test_cors_preflight_succeeds_for_loopback_origins(origin, path):
    client = TestClient(main.app)
    response = client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, x-csrf-token",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"
    allow_methods = response.headers.get("access-control-allow-methods", "")
    assert "POST" in allow_methods
    allow_headers = response.headers.get("access-control-allow-headers", "").lower()
    assert "content-type" in allow_headers
    assert "x-csrf-token" in allow_headers


def test_cors_preflight_rejects_untrusted_origin():
    client = TestClient(main.app)
    response = client.options(
        "/plan",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_post_plan_reaches_fastapi_with_localhost_origin(monkeypatch):
    security_utils.api_rate_limiter.reset()

    async def fake_generate_content_async(*args, **kwargs):
        return SimpleNamespace(text="1. Task Understanding\nBuild a sample app.")

    monkeypatch.setattr(ai_client, "generate_content_async", fake_generate_content_async)
    client = TestClient(main.app)
    response = client.post(
        "/plan",
        headers={"Origin": "http://localhost:5173", "Content-Type": "application/json"},
        json={"task": "Build a simple CLI calculator"},
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    data = response.json()
    assert data["status"] == "planned"
    assert "Task Understanding" in data["plan"]
    security_utils.api_rate_limiter.reset()


def test_core_endpoints_and_unconfigured_github_status(monkeypatch):
    for var in (
        "GITHUB_APP_CLIENT_ID",
        "GITHUB_APP_CLIENT_SECRET",
        "GITHUB_APP_CALLBACK_URL",
        "GITHUB_TOKEN_ENCRYPTION_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    client = TestClient(main.app)
    for path in ("/projects", "/health", "/ready", "/ai/status", "/orchestrate/runs"):
        res = client.get(path, headers={"Origin": "http://localhost:5173"})
        assert res.status_code == 200, path
        assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"

    gh = client.get("/auth/github/status", headers={"Origin": "http://localhost:5173"})
    assert gh.status_code == 503
    assert gh.headers.get("access-control-allow-origin") == "http://localhost:5173"
