"""P1 tests: centralized Gemini AI service, structured review, and async safety."""

from __future__ import annotations

import asyncio
import json
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import (
    ai_client,
    code_review,
    dependency_analyzer,
    documentation_generator,
    code_optimizer,
    main,
    project_health,
    unit_test_generator,
)


def test_ai_client_reads_gemini_model_and_config_from_env(monkeypatch):
    ai_client.reset_client()
    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom-test-model")
    monkeypatch.setenv("GEMINI_TIMEOUT_MS", "45000")
    monkeypatch.setenv("GEMINI_RETRY_ATTEMPTS", "3")
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-test-key")

    status = ai_client.get_status()

    assert status == {
        "provider": "google-gemini",
        "configured": True,
        "model": "gemini-custom-test-model",
        "timeout_ms": 45000,
        "retry_attempts": 3,
    }
    assert "super-secret-test-key" not in json.dumps(status)


def test_ai_client_lazy_init_caches_and_rebuilds_on_key_change(monkeypatch):
    ai_client.reset_client()
    created = []

    class FakeClient:
        def __init__(self, **kwargs):
            created.append(kwargs)
            self.models = SimpleNamespace(
                generate_content=lambda **call: SimpleNamespace(text="OK", model=call["model"])
            )

    monkeypatch.setattr(ai_client.genai, "Client", FakeClient)
    monkeypatch.setenv("GEMINI_API_KEY", "key-one")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-model-a")

    first = ai_client.get_client()
    second = ai_client.get_client()
    assert first is second
    assert len(created) == 1
    assert created[0]["http_options"].timeout == ai_client.DEFAULT_TIMEOUT_MS

    res = ai_client.generate_content(contents="hi")
    assert res.model == "gemini-model-a"

    monkeypatch.setenv("GEMINI_API_KEY", "key-two")
    third = ai_client.get_client()
    assert third is not first
    assert len(created) == 2
    ai_client.reset_client()


def test_ai_client_missing_api_key_raises_without_leaking_values(monkeypatch):
    ai_client.reset_client()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_client, "_load_env_if_needed", lambda: None)

    assert ai_client.is_configured() is False
    with pytest.raises(ai_client.AIConfigurationError) as exc_info:
        ai_client.get_client()
    assert "GEMINI_API_KEY" in str(exc_info.value)


def test_app_health_and_ai_status_work_without_gemini_api_key(monkeypatch):
    ai_client.reset_client()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_client, "_load_env_if_needed", lambda: None)

    client = TestClient(main.app)
    assert client.get("/health").status_code == 200
    status = client.get("/ai/status")
    assert status.status_code == 200
    assert status.json()["configured"] is False
    assert client.get("/projects").status_code == 200

    # AI endpoints return 503 cleanly instead of crashing startup
    task_resp = client.post("/task", json={"task": "hello"})
    assert task_resp.status_code == 503
    plan_resp = client.post("/plan", json={"task": "hello"})
    assert plan_resp.status_code == 503


def test_missing_api_key_returns_503_across_ai_modules(monkeypatch):
    ai_client.reset_client()
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_client, "_load_env_if_needed", lambda: None)

    with pytest.raises(Exception) as opt_err:
        code_optimizer.optimize_project({"main.py": "print(1)\n"})
    assert getattr(opt_err.value, "status_code", None) == 503

    with pytest.raises(Exception) as doc_err:
        documentation_generator.generate_documentation("demo", {"main.py": "print(1)\n"})
    assert getattr(doc_err.value, "status_code", None) == 503


def test_app_imports_in_fresh_process_without_gemini_api_key():
    env = {
        "PATH": subprocess.os.environ.get("PATH", ""),
        "SYSTEMROOT": subprocess.os.environ.get("SYSTEMROOT", ""),
        "WINDIR": subprocess.os.environ.get("WINDIR", ""),
        "TEMP": subprocess.os.environ.get("TEMP", ""),
        "TMP": subprocess.os.environ.get("TMP", ""),
        "GEMINI_API_KEY": "",
    }
    import sys
    proc = subprocess.run(
        [sys.executable, "-c", "from backend.main import app; print('IMPORT_OK', app.title)"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "IMPORT_OK" in proc.stdout


def test_structured_code_review_validates_evidence_and_drops_hallucinations(tmp_path, monkeypatch):
    project = tmp_path / "demo_a1b2c3d4"
    project.mkdir()
    (project / "app.py").write_text("value = eval(user_input)\nprint(value)\n", encoding="utf-8")

    payload = {
        "score": 68,
        "summary": "Contains an unsafe eval call.",
        "overview": "Tiny script.",
        "security_review": "eval executes arbitrary code.",
        "performance_review": "Acceptable.",
        "quality_review": "Readable.",
        "verdict": "Replace eval immediately.",
        "findings": [
            {
                "title": "Unsafe eval usage",
                "description": "eval executes untrusted input.",
                "severity": "high",
                "file_path": "app.py",
                "line_number": 1,
                "evidence": "value = eval(user_input)",
                "recommendation": "Use ast.literal_eval or explicit parsing.",
            },
            {
                "title": "Hallucinated bug",
                "description": "Does not exist in source.",
                "severity": "critical",
                "file_path": "app.py",
                "line_number": 9,
                "evidence": "nonexistent_function()",
                "recommendation": "Ignore.",
            },
            {
                "title": "Missing file claim",
                "description": "File does not exist.",
                "severity": "medium",
                "file_path": "ghost.py",
                "line_number": 1,
                "evidence": "value = eval(user_input)",
                "recommendation": "Ignore.",
            },
        ],
    }

    monkeypatch.setattr(code_review, "normalize_project_id", lambda v: v.lower())
    monkeypatch.setattr(code_review, "find_project", lambda v: project)
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kwargs: SimpleNamespace(text=json.dumps(payload)),
    )

    result = asyncio.run(code_review.review_project(code_review.CodeReviewRequest(project_id="a1b2c3d4")))

    assert result["structured"] is True
    assert result["score"] == 68
    assert result["summary"] == "Contains an unsafe eval call."
    assert "**Score:** 68/100" in result["review"]
    assert len(result["findings"]) == 1
    assert result["findings"][0]["source"] == "Code Review"
    assert result["findings"][0]["status"] == "confirmed"
    assert result["findings"][0]["file_path"] == "app.py"
    assert result["findings"][0]["severity"] == "high"
    assert result["findings"][0]["evidence"] == ["value = eval(user_input)"]


def test_project_health_calculates_deterministic_score_from_structured_review():
    health_checks = {
        "code_review": {"status": "completed", "result": {"score": 85, "review": "No regex needed"}},
        "testing": {"status": "completed", "result": {"total_tests": 8, "passed": 8}},
        "security": {"status": "completed", "result": {"high": 0, "medium": 0, "low": 0}},
        "dependencies": {"status": "completed", "result": {"total_imports_not_declared": 0}},
    }
    scored = project_health.calculate_health_score(health_checks)
    assert scored["complete"] is True
    assert scored["score"] == 94
    assert scored["category"] == "Excellent"

    incomplete = dict(health_checks)
    incomplete["code_review"] = {"status": "completed", "result": {"score": None}}
    assert project_health.calculate_health_score(incomplete)["complete"] is False


def test_dependency_analyzer_uses_asyncio_to_thread(tmp_path, monkeypatch):
    calls = []

    async def fake_to_thread(func, *args, **kwargs):
        calls.append(func.__name__)
        return func(*args, **kwargs)

    monkeypatch.setattr(dependency_analyzer.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(dependency_analyzer, "normalize_project_id", lambda v: v.lower())
    monkeypatch.setattr(dependency_analyzer, "get_project_directory", lambda v: tmp_path)
    monkeypatch.setattr(dependency_analyzer, "analyze_dependencies", lambda path: ([], []))

    result = asyncio.run(
        dependency_analyzer.analyze_project_dependencies(
            dependency_analyzer.DependencyAnalysisRequest(project_id="a1b2c3d4")
        )
    )
    assert result["status"] == "completed"
    assert calls == ["<lambda>"]


def test_unit_test_runner_uses_asyncio_to_thread(tmp_path, monkeypatch):
    project_dir = tmp_path / "async_test_a1b2c3d4"
    tests_dir = project_dir / "tests"
    tests_dir.mkdir(parents=True)
    test_file = tests_dir / "test_ok.py"
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    calls = []

    async def fake_to_thread(func, *args, **kwargs):
        calls.append(func)
        return subprocess.CompletedProcess(args[0], 0, "1 passed", "")

    monkeypatch.setattr(unit_test_generator.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(unit_test_generator, "normalize_project_id", lambda v: v.lower())
    monkeypatch.setattr(unit_test_generator, "get_project_directory", lambda v: project_dir)
    monkeypatch.setattr(unit_test_generator, "resolve_project_path", lambda root, rel, **kw: root / rel)
    monkeypatch.setattr(unit_test_generator, "enumerate_project_files", lambda *a, **kw: [test_file])

    result = asyncio.run(unit_test_generator.run_unit_tests("a1b2c3d4"))
    assert result["status"] == "passed"
    assert calls == [subprocess.run]
