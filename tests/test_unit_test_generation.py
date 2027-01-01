"""Regression tests for POST /generate-unit-tests failure handling and safety."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import ai_client, main, project_store, unit_test_generator


@pytest.fixture
def ut_env(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / "sample_proj_abcd1234"
    project_dir.mkdir(parents=True)
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(unit_test_generator, "BASE_DIR", tmp_path)
    monkeypatch.setattr(unit_test_generator, "GENERATED_PROJECTS_DIR", projects_root)
    return {
        "project_id": "abcd1234",
        "project_dir": project_dir,
        "client": TestClient(main.app),
    }


def test_extract_file_source_returns_none_when_missing_from_bundle():
    bundle = "--- FILE: main.py ---\nprint('hi')\n\n--- FILE: sms.py ---\nx = 1\n"
    assert unit_test_generator.extract_file_source(bundle, "calculator.py") is None
    assert unit_test_generator.extract_file_source(bundle, "sms.py") == "x = 1"


def test_existing_malformed_test_file_reported_and_excluded_from_ai_prompt(ut_env, monkeypatch):
    app_file = ut_env["project_dir"] / "sms.py"
    app_file.write_text("class SMS:\n    def count(self):\n        return 0\n", encoding="utf-8")
    broken_test = ut_env["project_dir"] / "test_sms.py"
    original_broken = "def:\n    pass\n"
    broken_test.write_text(original_broken, encoding="utf-8")

    observed = {}

    def fake_ai(**kwargs):
        observed["prompt"] = str(kwargs.get("contents", ""))
        return SimpleNamespace(
            text=json.dumps({
                "framework": "pytest",
                "summary": "Generated SMS unit tests.",
                "test_files": [
                    {
                        "filename": "tests/test_sms_unit.py",
                        "content": "from sms import SMS\n\ndef test_count():\n    assert SMS().count() == 0\n",
                    }
                ],
            })
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    res = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["generation_mode"] == "ai"
    assert data["used_fallback"] is False
    assert data["total_files"] == 1
    assert "test_sms.py" not in observed["prompt"]
    assert data["existing_test_diagnostics"][0]["path"] == "test_sms.py"
    assert data["existing_test_diagnostics"][0]["status"] == "invalid_syntax"
    assert data["existing_test_diagnostics"][0]["line"] == 1
    assert broken_test.read_text(encoding="utf-8") == original_broken


def test_valid_source_without_existing_tests_succeeds(ut_env, monkeypatch):
    (ut_env["project_dir"] / "math_ops.py").write_text(
        "def double(x):\n    return x * 2\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kw: SimpleNamespace(
            text=json.dumps({
                "framework": "pytest",
                "summary": "Tests double().",
                "test_files": [
                    {
                        "filename": "tests/test_math_ops.py",
                        "content": "from math_ops import double\n\ndef test_double():\n    assert double(3) == 6\n",
                    }
                ],
            })
        ),
    )

    res = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res.status_code == 200
    data = res.json()
    assert data["total_files"] == 1
    assert data["existing_test_diagnostics"] == []
    assert data["skipped_existing_files"] == []
    assert (ut_env["project_dir"] / "tests" / "test_math_ops.py").is_file()


def test_existing_valid_test_file_is_never_overwritten(ut_env, monkeypatch):
    (ut_env["project_dir"] / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    tests_dir = ut_env["project_dir"] / "tests"
    tests_dir.mkdir()
    existing_test = tests_dir / "test_app.py"
    original_content = "def test_keep_me():\n    assert True\n"
    existing_test.write_text(original_content, encoding="utf-8")

    # Case 1: Only collides with existing test file -> 409, preserved untouched
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kw: SimpleNamespace(
            text=json.dumps({
                "framework": "pytest",
                "test_files": [
                    {
                        "filename": "tests/test_app.py",
                        "content": "def test_overwrite():\n    assert False\n",
                    }
                ],
            })
        ),
    )
    res_conflict = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res_conflict.status_code == 409
    assert res_conflict.json()["detail"]["code"] == "protected_test_file_exists"
    assert existing_test.read_text(encoding="utf-8") == original_content

    # Case 2: Mixed existing + new -> writes only new, preserves existing
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kw: SimpleNamespace(
            text=json.dumps({
                "framework": "pytest",
                "test_files": [
                    {
                        "filename": "tests/test_app.py",
                        "content": "def test_overwrite():\n    assert False\n",
                    },
                    {
                        "filename": "tests/test_app_extra.py",
                        "content": "from app import greet\n\ndef test_greet():\n    assert greet() == 'hi'\n",
                    },
                ],
            })
        ),
    )
    res_mixed = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res_mixed.status_code == 200
    data = res_mixed.json()
    assert [f["filename"] for f in data["test_files"]] == ["tests/test_app_extra.py"]
    assert [f["filename"] for f in data["skipped_existing_files"]] == ["tests/test_app.py"]
    assert existing_test.read_text(encoding="utf-8") == original_content
    assert (tests_dir / "test_app_extra.py").is_file()


def test_invalid_application_source_returns_422_without_calling_ai(ut_env, monkeypatch):
    (ut_env["project_dir"] / "broken_app.py").write_text("def broken(\n", encoding="utf-8")

    def should_not_call(**kw):
        pytest.fail("Gemini must not be called when all application source files have syntax errors")

    monkeypatch.setattr(ai_client, "generate_content", should_not_call)

    res = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert detail["code"] == "invalid_application_source"
    assert detail["source_diagnostics"][0]["path"] == "broken_app.py"
    assert detail["source_diagnostics"][0]["status"] == "invalid_syntax"


def test_ai_syntax_error_with_non_calculator_project_returns_structured_422(ut_env, monkeypatch):
    (ut_env["project_dir"] / "sms.py").write_text("class SMS:\n    pass\n", encoding="utf-8")
    tests_dir = ut_env["project_dir"] / "tests"
    tests_dir.mkdir()
    malformed_existing = tests_dir / "test_sms.py"
    original_malformed = "\n\n\n\n\ndef:\n    pass\n"
    malformed_existing.write_text(original_malformed, encoding="utf-8")

    # Gemini generates invalid Python on line 6
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kw: SimpleNamespace(
            text=json.dumps({
                "framework": "pytest",
                "test_files": [
                    {
                        "filename": "tests/test_sms.py",
                        "content": "\n\n\n\n\ndef:\n    pass\n",
                    }
                ],
            })
        ),
    )

    res = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert detail["code"] == "unit_test_generation_failed"
    assert detail["fallback_status"] == "not_applicable"
    assert "illegal target for annotation" not in json.dumps(detail).lower()
    assert "calculator.py was not found" in detail["fallback_reason"]
    assert "line 6" in detail["ai_error"]
    assert detail["existing_test_diagnostics"][0]["path"] == "tests/test_sms.py"
    assert detail["existing_test_diagnostics"][0]["line"] == 6
    assert malformed_existing.read_text(encoding="utf-8") == original_malformed


def test_ai_failure_with_calculator_project_uses_fallback_successfully(ut_env, monkeypatch):
    (ut_env["project_dir"] / "calculator.py").write_text(
        "class Calculator:\n"
        "    def add(self, a, b): return a + b\n"
        "    def subtract(self, a, b): return a - b\n"
        "    def multiply(self, a, b): return a * b\n"
        "    def divide(self, a, b):\n"
        "        if b == 0: raise ValueError('zero')\n"
        "        return a / b\n",
        encoding="utf-8",
    )

    def fail_ai(**kw):
        raise RuntimeError("Simulated AI failure")

    monkeypatch.setattr(ai_client, "generate_content", fail_ai)
    res = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res.status_code == 200
    data = res.json()
    assert data["used_fallback"] is True
    assert data["generation_mode"] == "fallback"
    assert [f["filename"] for f in data["test_files"]] == ["tests/test_calculator.py"]
    assert (ut_env["project_dir"] / "tests" / "test_calculator.py").is_file()


def test_missing_key_returns_503_and_unexpected_error_is_sanitized(ut_env, monkeypatch):
    (ut_env["project_dir"] / "app.py").write_text("x = 1\n", encoding="utf-8")

    def raise_cfg(**kw):
        raise ai_client.AIConfigurationError("GEMINI_API_KEY is not configured.")

    monkeypatch.setattr(ai_client, "generate_content", raise_cfg)
    res_503 = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res_503.status_code == 503

    def boom(_dir):
        raise RuntimeError("Traceback secret AIzaSyD1234567890abcdefghijklmnop")

    monkeypatch.setattr(unit_test_generator, "collect_project_sources", boom)
    res_500 = ut_env["client"].post("/generate-unit-tests", json={"project_id": ut_env["project_id"]})
    assert res_500.status_code == 500
    body = res_500.text
    assert "AIzaSyD1234567890" not in body
    assert "Traceback" not in body
