"""Final orchestration and autonomous repair verification tests (mocked AI, no live calls)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    ai_client,
    auto_repair,
    code_review,
    dependency_analyzer,
    main,
    orchestrator,
    project_store,
    security_scanner,
    unit_test_generator,
)


@pytest.fixture
def orch_env(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    runs_root = tmp_path / "orchestration_runs"
    previews_root = tmp_path / "repair_previews"
    backups_root = tmp_path / "repair_backups"
    project_dir = projects_root / "orch_sample_cafe1234"
    (project_dir / "tests").mkdir(parents=True)

    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(orchestrator, "BASE_DIR", tmp_path)
    monkeypatch.setattr(orchestrator, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(orchestrator, "RUNS_DIR", runs_root)
    monkeypatch.setattr(auto_repair, "BASE_DIR", tmp_path)
    monkeypatch.setattr(auto_repair, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(auto_repair, "PREVIEWS_DIR", previews_root)
    monkeypatch.setattr(auto_repair, "BACKUPS_DIR", backups_root)
    monkeypatch.setattr(security_scanner, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(dependency_analyzer, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(unit_test_generator, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(code_review, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(
        dependency_analyzer,
        "check_pypi",
        lambda _name: {"latest_version": None, "status": "checked"},
    )
    return {
        "tmp_path": tmp_path,
        "project_id": "cafe1234",
        "project_dir": project_dir,
        "runs_root": runs_root,
        "previews_root": previews_root,
        "backups_root": backups_root,
    }


def _mock_review_json():
    return SimpleNamespace(
        text=json.dumps(
            {
                "score": 80,
                "summary": "Review complete.",
                "overview": "Simple module.",
                "findings": [],
            }
        )
    )


def test_scenario_1_app_source_bug_full_loop_verified_and_persisted(orch_env, monkeypatch):
    app_file = orch_env["project_dir"] / "app.py"
    test_file = orch_env["project_dir"] / "tests" / "test_app.py"
    original_test = b"from app import add\ndef test_add():\n    assert add(2, 3) == 5\n"
    app_file.write_bytes(b"def add(a, b):\n    return a - b\n")
    test_file.write_bytes(original_test)

    observed_repair_prompts = []

    def fake_ai(**kwargs):
        prompt = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in prompt:
            return SimpleNamespace(text="1. Diagnose failure. 2. Repair app.py. 3. Verify.")
        if "score" in prompt and "findings" in prompt:
            return _mock_review_json()
        observed_repair_prompts.append(prompt)
        return SimpleNamespace(
            text=json.dumps(
                {
                    "summary": "Fix add() to return a + b.",
                    "changes": [
                        {
                            "path": "app.py",
                            "content": "def add(a, b):\n    return a + b\n",
                            "reason": "Subtraction instead of addition.",
                            "evidence": "return a - b",
                        }
                    ],
                }
            )
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    run = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix add"}).json()
    run_id = run["run_id"]
    assert run["status"] == "awaiting_plan_approval"

    # Approval enforced before plan advancement
    assert client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": False}).status_code == 400

    # Approve plan -> tests fail -> repair preview ready
    run = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert run["status"] == "awaiting_repair_approval"
    assert run["current_stage"] == "repair"
    assert run["repair_preview"]["status"] == "preview_ready"
    assert run["repair_preview"]["repair_id"]
    assert run["repair_preview"]["ai_called"] is True
    assert [i["path"] for i in run["repair_preview"]["changes"]] == ["app.py"]
    assert len(observed_repair_prompts) == 1
    assert "--- FILE: tests/test_app.py ---" not in observed_repair_prompts[0]
    assert "return a - b" in app_file.read_text(encoding="utf-8")

    # Approval enforced before repair application
    assert client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": False}).status_code == 400

    # Approve repair -> applied -> pytest passes -> completed_verified
    run = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert run["status"] == "completed_verified"
    assert run["current_stage"] == "ready_for_pr"
    assert run["repair_apply_result"]["verification"]["status"] == "passed"
    assert "return a + b" in app_file.read_text(encoding="utf-8")
    assert test_file.read_bytes() == original_test

    # Persistence check: GET matches disk JSON
    fetched = client.get(f"/orchestrate/runs/{run_id}").json()
    persisted = json.loads((orch_env["runs_root"] / f"{run_id}.json").read_text(encoding="utf-8"))
    assert fetched["status"] == persisted["status"] == "completed_verified"
    assert fetched["revision"] == persisted["revision"]


def test_scenario_2_protected_test_syntax_error_transitions_manual_without_ai(orch_env, monkeypatch):
    app_file = orch_env["project_dir"] / "app.py"
    test_file = orch_env["project_dir"] / "tests" / "test_broken.py"
    original_test = b"def:\n    pass\n"
    app_file.write_bytes(b"def ok():\n    return True\n")
    test_file.write_bytes(original_test)

    def fake_ai(**kwargs):
        prompt = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in prompt:
            return SimpleNamespace(text="1. Inspect failure.")
        if "score" in prompt and "findings" in prompt:
            return _mock_review_json()
        pytest.fail("Gemini repair must NOT be called for protected test-file-only syntax errors")

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    run = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix failure"}).json()
    run_id = run["run_id"]

    advanced = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True})
    assert advanced.status_code == 200
    run = advanced.json()

    assert run["status"] == "awaiting_manual_verification"
    assert run["status"] != "awaiting_repair_approval"
    assert run["current_stage"] == "verification"
    assert run["repair_preview"]["status"] == "no_eligible_repair_targets"
    assert run["repair_preview"]["repair_id"] is None
    assert run["repair_preview"]["ai_called"] is False
    assert run["repair_preview"]["protected_test_issues"][0]["path"] == "tests/test_broken.py"
    assert run["repair_preview"]["protected_test_issues"][0]["line"] == 1
    assert any(
        step["step"] == "repair_preview" and step["status"] == "unavailable"
        for step in run["steps"]
    )
    assert test_file.read_bytes() == original_test
    # Cannot approve a run that has no repair target
    assert client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).status_code == 409


def test_scenario_3_mixed_source_and_protected_test_issues(orch_env, monkeypatch):
    app_file = orch_env["project_dir"] / "app.py"
    broken_test = orch_env["project_dir"] / "tests" / "test_syntax.py"
    original_test = b"def:\n    pass\n"
    app_file.write_bytes(b"def broken(\n")  # real app syntax error
    broken_test.write_bytes(original_test)   # real protected test syntax error

    observed_prompt = {}

    def fake_ai(**kwargs):
        prompt = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in prompt:
            return SimpleNamespace(text="1. Repair app.py only.")
        if "score" in prompt and "findings" in prompt:
            return _mock_review_json()
        observed_prompt["text"] = prompt
        # Simulate AI also attempting to propose an edit to the protected test file.
        return SimpleNamespace(
            text=json.dumps(
                {
                    "summary": "Fix app.py and attempt test edit.",
                    "changes": [
                        {
                            "path": "app.py",
                            "content": "def broken():\n    return 1\n",
                            "reason": "Close parenthesis.",
                        },
                        {
                            "path": "tests/test_syntax.py",
                            "content": "def test_fixed():\n    assert True\n",
                            "reason": "Attempted test fix.",
                        },
                    ],
                }
            )
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    run = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix app"}).json()
    run_id = run["run_id"]
    run = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()

    # Prompt contained only eligible app file, never editable test file contents
    assert "--- FILE: app.py ---" in observed_prompt["text"]
    assert "--- FILE: tests/test_syntax.py ---" not in observed_prompt["text"]
    assert "EXCLUDED PROTECTED TEST-FILE ISSUES" in observed_prompt["text"]

    preview = run["repair_preview"]
    assert preview["status"] == "preview_ready"
    assert [c["path"] for c in preview["changes"]] == ["app.py"]
    assert [r["path"] for r in preview["rejected_changes"]] == ["tests/test_syntax.py"]
    assert [i["path"] for i in preview["protected_test_issues"]] == ["tests/test_syntax.py"]
    assert run["status"] == "awaiting_repair_approval"

    # Approve -> only app.py is modified; tests/test_syntax.py remains untouched
    after = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert after["repair_apply_result"]["files_modified"] == ["app.py"]
    assert app_file.read_text(encoding="utf-8") == "def broken():\n    return 1\n"
    assert broken_test.read_bytes() == original_test
    # Because test_syntax.py still fails pytest, run must NOT report completed_verified
    assert after["status"] == "repair_verification_failed"
    assert after["status"] != "completed_verified"


def test_scenario_4_failed_verification_allows_rollback_and_blocks_verified_state(orch_env, monkeypatch):
    app_file = orch_env["project_dir"] / "app.py"
    test_file = orch_env["project_dir"] / "tests" / "test_app.py"
    original_app = b"def add(a, b):\n    return a - b\n"
    original_test = b"from app import add\ndef test_add():\n    assert add(2, 3) == 5\n"
    app_file.write_bytes(original_app)
    test_file.write_bytes(original_test)

    def fake_ai(**kwargs):
        prompt = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in prompt:
            return SimpleNamespace(text="1. Attempt repair.")
        if "score" in prompt and "findings" in prompt:
            return _mock_review_json()
        return SimpleNamespace(
            text=json.dumps(
                {
                    "summary": "Wrong fix using multiplication.",
                    "changes": [
                        {
                            "path": "app.py",
                            "content": "def add(a, b):\n    return a * b\n",
                            "reason": "Incorrect attempt.",
                        }
                    ],
                }
            )
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    run = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix add"}).json()
    run_id = run["run_id"]
    run = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert run["status"] == "awaiting_repair_approval"

    after = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert after["status"] == "repair_verification_failed"
    assert after["status"] != "completed_verified"
    assert after["current_stage"] == "repair_failed"
    repair_id = after["repair_apply_result"]["repair_id"]
    assert app_file.read_text(encoding="utf-8") == "def add(a, b):\n    return a * b\n"

    # Rollback restores exact original source and leaves test untouched
    rollback = client.post(
        "/rollback-repair",
        json={"project_id": "cafe1234", "repair_id": repair_id},
    )
    assert rollback.status_code == 200
    assert rollback.json()["restored_files"] == ["app.py"]
    assert app_file.read_bytes() == original_app
    assert test_file.read_bytes() == original_test


def test_empty_ai_repair_and_stale_preview_and_concurrent_lock(orch_env, monkeypatch):
    app_file = orch_env["project_dir"] / "app.py"
    test_file = orch_env["project_dir"] / "tests" / "test_app.py"
    app_file.write_bytes(b"def add(a, b):\n    return a - b\n")
    test_file.write_bytes(b"from app import add\ndef test_add():\n    assert add(2, 3) == 5\n")

    mode = {"response": "empty"}

    def fake_ai(**kwargs):
        prompt = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in prompt:
            return SimpleNamespace(text="1. Plan.")
        if "score" in prompt and "findings" in prompt:
            return _mock_review_json()
        if mode["response"] == "empty":
            return SimpleNamespace(text=json.dumps({"summary": "No changes.", "changes": []}))
        return SimpleNamespace(
            text=json.dumps(
                {
                    "summary": "Fix add.",
                    "changes": [{"path": "app.py", "content": "def add(a, b):\n    return a + b\n", "reason": "Fix."}],
                }
            )
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    # Empty AI repair -> awaiting_manual_verification (NOT stuck in awaiting_repair_approval)
    run_empty = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix add"}).json()
    res_empty = client.post(f"/orchestrate/runs/{run_empty['run_id']}/advance", json={"approved": True}).json()
    assert res_empty["status"] == "awaiting_manual_verification"
    assert res_empty["repair_preview"]["files_changed"] == 0

    # Stale preview -> 409 during apply marks run failed and preserves user's edit
    mode["response"] = "fix"
    run_stale = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Fix add"}).json()
    run_id = run_stale["run_id"]
    run_stale = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert run_stale["status"] == "awaiting_repair_approval"

    app_file.write_bytes(b"def add(a, b):\n    return a + b + 0  # user edit\n")
    after_stale = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).json()
    assert after_stale["status"] == "failed"
    assert "changed after the preview" in after_stale["error"]
    assert "user edit" in app_file.read_text(encoding="utf-8")

    # Concurrent lock protection rejects second simultaneous advance
    run_lock = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Lock check"}).json()
    lock_run_id = run_lock["run_id"]
    token = orchestrator._acquire_run_lock(lock_run_id, ttl_seconds=60)
    try:
        busy = client.post(f"/orchestrate/runs/{lock_run_id}/advance", json={"approved": True})
        assert busy.status_code == 409
    finally:
        orchestrator._release_run_lock(lock_run_id, token)

    # Stale token cannot overwrite persisted state
    with pytest.raises(HTTPException) as exc_info:
        orchestrator._save_run(orchestrator._load_run(lock_run_id), lock_token="stale-token")
    assert exc_info.value.status_code == 409
