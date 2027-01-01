"""P0 stabilization and security regression tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    auto_repair,
    github_auth,
    github_code_changes,
    issue_analysis,
    main,
    project_runner,
    project_store,
    unit_test_generator,
)
from backend.auth_store import AuthStore
from backend.github_auth import AuthenticatedGitHubSession


SECRET_ENV_VARS = {
    "GEMINI_API_KEY": "test-gemini-secret-value-12345",
    "GITHUB_APP_CLIENT_SECRET": "test-github-secret-value-67890",
    "GITHUB_TOKEN_ENCRYPTION_KEY": "test-encryption-key-secret-abcde",
    "DEV_PILOT_CUSTOM_SECRET": "test-custom-secret-xyz",
}


def test_safe_subprocess_env_strips_secrets_and_sets_safe_python_flags(monkeypatch):
    for key, value in SECRET_ENV_VARS.items():
        monkeypatch.setenv(key, value)

    env = project_store.safe_subprocess_env()

    for key in SECRET_ENV_VARS:
        assert key not in env
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["PYTHONNOUSERSITE"] == "1"


def test_auto_repair_run_project_tests_does_not_leak_env_secrets(tmp_path, monkeypatch):
    for key, value in SECRET_ENV_VARS.items():
        monkeypatch.setenv(key, value)

    project_dir = tmp_path / "env_check_11111111"
    tests_dir = project_dir / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_env_isolation.py").write_text(
        "import os\n"
        "def test_secrets_absent():\n"
        "    for key in ('GEMINI_API_KEY', 'GITHUB_APP_CLIENT_SECRET', "
        "'GITHUB_TOKEN_ENCRYPTION_KEY', 'DEV_PILOT_CUSTOM_SECRET'):\n"
        "        assert key not in os.environ, f'Leaked {key}'\n"
        "    assert os.environ.get('PYTHONDONTWRITEBYTECODE') == '1'\n",
        encoding="utf-8",
    )

    result = auto_repair.run_project_tests(project_dir)

    assert result["status"] == "passed", result["stdout"] + result["stderr"]
    assert result["return_code"] == 0


def test_unit_test_runner_does_not_leak_env_secrets(tmp_path, monkeypatch):
    for key, value in SECRET_ENV_VARS.items():
        monkeypatch.setenv(key, value)

    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / "env_unit_22222222"
    tests_dir = project_dir / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_env_isolation.py").write_text(
        "import os\n"
        "def test_secrets_absent():\n"
        "    for key in ('GEMINI_API_KEY', 'GITHUB_APP_CLIENT_SECRET', "
        "'GITHUB_TOKEN_ENCRYPTION_KEY', 'DEV_PILOT_CUSTOM_SECRET'):\n"
        "        assert key not in os.environ, f'Leaked {key}'\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(unit_test_generator, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)

    result = asyncio.run(unit_test_generator.run_unit_tests("22222222"))

    assert result["status"] == "passed", result["stdout"] + result["stderr"]
    assert result["passed"] == 1
    assert result["failed"] == 0


def test_project_runner_does_not_leak_env_secrets(tmp_path, monkeypatch):
    for key, value in SECRET_ENV_VARS.items():
        monkeypatch.setenv(key, value)

    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / "env_run_33333333"
    project_dir.mkdir(parents=True)
    (project_dir / "main.py").write_text(
        "import os\n"
        "leaked = [k for k in ('GEMINI_API_KEY', 'GITHUB_APP_CLIENT_SECRET', "
        "'GITHUB_TOKEN_ENCRYPTION_KEY', 'DEV_PILOT_CUSTOM_SECRET') if k in os.environ]\n"
        "assert not leaked, f'Leaked: {leaked}'\n"
        "print('OK')\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(project_runner, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)

    result = project_runner.run_project("33333333", project_runner.RunRequest())

    assert result["status"] == "completed", result["stderr"]
    assert result["stdout"].strip() == "OK"


def test_github_code_changes_preserves_application_error_on_apply_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *args, **kwargs: None))
    db_path = tmp_path / "auth.sqlite3"
    key = Fernet.generate_key().decode("ascii")
    store = AuthStore(db_path, key)
    user_id = "123456"
    plan_id = "a" * 32
    change_id = "b" * 32
    commit_sha = "c" * 40
    repo_id = 42

    plan_payload = {
        "schema_version": "1.0",
        "repository_id": repo_id,
        "repository_name": "owner/repo",
        "issue_number": 7,
        "issue_title": "Fix bug",
        "analyzed_commit_sha": commit_sha,
        "issue_analysis": {
            "problem_summary": "Bug",
            "main_objective": "Fix it",
            "functional_requirements": [],
            "expected_behavior": [],
            "constraints": [],
            "acceptance_criteria": [],
            "missing_information": [],
            "ambiguities": [],
        },
        "problem_and_expected_outcome": "Fix the bug",
        "potentially_affected_files": [
            {
                "path": "app.py",
                "reasoning": "Likely file",
                "evidence": "path and repository structure only; source not inspected",
            }
        ],
        "implementation_steps": [{"order": 1, "action": "Update app.py", "depends_on": []}],
        "risks_and_edge_cases": [],
        "suggested_tests": [],
        "acceptance_criteria": [],
        "uncertainties_or_questions": [],
    }
    store.save_github_issue_plan(
        user_id,
        plan_id=plan_id,
        repository_id=repo_id,
        issue_number=7,
        commit_sha=commit_sha,
        plan_json=json.dumps(plan_payload),
    )
    store.update_github_issue_plan_status(user_id, plan_id, "Approved")

    import hashlib
    rel_path = hashlib.sha256(f"{user_id}:{repo_id}:{plan_id}:{change_id}".encode("ascii")).hexdigest()
    record = store.create_github_code_change(
        user_id,
        change_id=change_id,
        repository_id=repo_id,
        issue_number=7,
        plan_id=plan_id,
        commit_sha=commit_sha,
        workspace_relative_path=rel_path,
    )
    store.transition_github_code_change(user_id, change_id, "approve")
    _root, directory = github_code_changes._change_directory(store, record)
    manifest = {
        "change_id": change_id,
        "repository_id": repo_id,
        "issue_number": 7,
        "plan_id": plan_id,
        "analyzed_commit_sha": commit_sha,
        "status": "Approved",
        "workspace_id": change_id,
        "changes": [
            {
                "path": "app.py",
                "change_type": "modify",
                "original_content": "x = 1\n",
                "original_sha256": hashlib.sha256(b"x = 1\n").hexdigest(),
                "proposed_content": "x = 2\n",
                "proposed_sha256": hashlib.sha256(b"x = 2\n").hexdigest(),
                "explanation": "Update x",
                "plan_step": 1,
            }
        ],
    }
    github_code_changes._save_manifest(directory, manifest)

    async def fake_csrf(_request, _auth):
        return None

    async def fake_selection(_request, _auth):
        return None, {"id": repo_id}

    def fail_apply(_dir, _manifest):
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(github_auth, "_store", lambda: store)
    from backend import github_repositories
    monkeypatch.setattr(github_repositories, "_require_selection_origin_and_csrf", fake_csrf)
    monkeypatch.setattr(github_code_changes, "_verified_selection", fake_selection)
    monkeypatch.setattr(github_code_changes, "_apply_changes", fail_apply)

    main.app.dependency_overrides[github_auth.require_github_session] = (
        lambda: AuthenticatedGitHubSession(github_user_id=user_id, github_login="tester")
    )
    try:
        client = TestClient(main.app)
        response = client.post(f"/auth/github/issue-code-changes/{change_id}/apply")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 409
    saved_manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    assert saved_manifest["status"] == "Failed"
    assert saved_manifest["application_error"] == "Application failed. Changes were rolled back where safe."


def test_issue_analysis_preserves_http_exception_status(monkeypatch):
    from backend import github_repositories

    async def fake_csrf(_request, _auth):
        return None

    async def fake_selection(_request, _auth):
        return SimpleNamespace(), {"id": 42, "owner_login": "o", "name": "r"}

    async def fake_load_issue(_client, _meta, _num):
        return {"issue_number": 1, "title": "Huge issue", "description": "x"}

    async def fake_structure(_client, _meta):
        return {"entries": []}

    async def fake_overview(_client, _meta, structure=None):
        return {"analyzed_commit_sha": "a" * 40}

    async def fake_analyze(_issue, _overview, _structure):
        raise HTTPException(status_code=413, detail="Issue analysis input exceeds the allowed size.")

    monkeypatch.setattr(github_repositories, "_require_selection_origin_and_csrf", fake_csrf)
    monkeypatch.setattr(issue_analysis, "_verified_selection", fake_selection)
    monkeypatch.setattr(issue_analysis, "_load_issue", fake_load_issue)
    monkeypatch.setattr(issue_analysis, "_retrieve_structure", fake_structure)
    monkeypatch.setattr(issue_analysis, "build_repository_overview", fake_overview)
    monkeypatch.setattr(issue_analysis, "serialize_repository_overview", lambda data: data)
    monkeypatch.setattr(issue_analysis, "analyze_issue", fake_analyze)

    main.app.dependency_overrides[github_auth.require_github_session] = (
        lambda: AuthenticatedGitHubSession(github_user_id="123", github_login="tester")
    )
    try:
        client = TestClient(main.app)
        response = client.post("/auth/github/issue-plans", json={"issue_number": 1})
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 413
    assert "exceeds the allowed size" in response.json()["detail"]
