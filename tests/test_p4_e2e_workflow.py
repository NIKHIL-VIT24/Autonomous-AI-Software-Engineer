"""P4 end-to-end mocked workflow tests covering orchestration, safety gates & failure modes."""

from __future__ import annotations

import asyncio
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
def e2e_env(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    runs_root = tmp_path / "orchestration_runs"
    previews_root = tmp_path / "repair_previews"
    backups_root = tmp_path / "repair_backups"
    project_dir = projects_root / "e2e_app_beef1234"
    (project_dir / "tests").mkdir(parents=True)
    app_file = project_dir / "app.py"
    app_file.write_bytes(b"def add(a, b):\n    return a - b\n")
    (project_dir / "tests" / "test_app.py").write_bytes(
        b"from app import add\ndef test_add():\n    assert add(2, 3) == 5\n"
    )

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

    monkeypatch.setattr(dependency_analyzer, "check_pypi", lambda _n: {"latest_version": None, "status": "checked"})
    return {"project_dir": project_dir, "app_file": app_file, "project_id": "beef1234"}


def test_e2e_autonomous_loop_plan_fail_repair_verify_ready(e2e_env, monkeypatch):
    def fake_ai(**kwargs):
        contents = str(kwargs.get("contents", ""))
        if "Produce a concise engineering plan" in contents:
            return SimpleNamespace(text="1. Fix add() subtraction bug.\n2. Run pytest.")
        if "score" in contents and "findings" in contents:
            return SimpleNamespace(
                text=json.dumps({
                    "score": 82,
                    "summary": "Bug in add function.",
                    "overview": "Simple math module.",
                    "findings": [],
                })
            )
        # Repair preview response
        return SimpleNamespace(
            text=json.dumps({
                "summary": "Change subtraction to addition in add().",
                "changes": [{
                    "path": "app.py",
                    "content": "def add(a, b):\n    return a + b\n",
                    "reason": "add() returned a - b instead of a + b",
                    "evidence": "return a - b",
                }],
            })
        )

    monkeypatch.setattr(ai_client, "generate_content", fake_ai)
    client = TestClient(main.app)

    # 1. Start run -> plan created, awaits approval
    started = client.post("/orchestrate/runs", json={"project_id": "beef1234", "task": "Fix add() bug"})
    assert started.status_code == 200
    run = started.json()
    run_id = run["run_id"]
    assert run["status"] == "awaiting_plan_approval"
    assert run["auto_merge_disabled"] is True
    assert run["isolation"]["sandboxed"] is False

    # 2. Invalid approval rejected
    assert client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": False}).status_code == 400

    # 3. Approve plan -> tests fail -> repair preview created -> awaits repair approval
    after_plan = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True})
    assert after_plan.status_code == 200
    run = after_plan.json()
    assert run["status"] == "awaiting_repair_approval"
    assert run["checks"]["testing"]["status"] == "failed"
    assert run["repair_preview"]["files_changed"] == 1
    assert "return a - b" in e2e_env["app_file"].read_text(encoding="utf-8")

    # 4. Approve repair -> applies fix -> pytest passes -> completed_verified!
    after_repair = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True})
    assert after_repair.status_code == 200
    run = after_repair.json()
    assert run["status"] == "completed_verified"
    assert run["current_stage"] == "ready_for_pr"
    assert run["repair_apply_result"]["verification"]["status"] == "passed"
    assert "return a + b" in e2e_env["app_file"].read_text(encoding="utf-8")

    # 5. Terminal state rejects further advance
    assert client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True}).status_code == 409


def test_e2e_cancellation_and_concurrent_runs_and_missing_key(e2e_env, monkeypatch):
    monkeypatch.setattr(ai_client, "generate_content", lambda **kw: SimpleNamespace(text="Plan A"))
    client = TestClient(main.app)

    r1 = client.post("/orchestrate/runs", json={"project_id": "beef1234", "task": "Task one"})
    r2 = client.post("/orchestrate/runs", json={"project_id": "beef1234", "task": "Task two"})
    assert r1.status_code == 200 and r2.status_code == 200
    id1, id2 = r1.json()["run_id"], r2.json()["run_id"]
    assert id1 != id2

    cancelled = client.post(f"/orchestrate/runs/{id1}/advance", json={"cancel": True})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # Second run remains completely unaffected.
    assert client.get(f"/orchestrate/runs/{id2}").json()["status"] == "awaiting_plan_approval"

    # Missing API key returns 503 and persists failed run cleanly.
    monkeypatch.undo()
    ai_client.reset_client()
    monkeypatch.setattr(project_store, "BASE_DIR", e2e_env["project_dir"].parent.parent)
    monkeypatch.setattr(orchestrator, "BASE_DIR", e2e_env["project_dir"].parent.parent)
    monkeypatch.setattr(orchestrator, "GENERATED_PROJECTS_DIR", e2e_env["project_dir"].parent)
    monkeypatch.setattr(orchestrator, "RUNS_DIR", e2e_env["project_dir"].parent.parent / "orchestration_runs")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_client, "_load_env_if_needed", lambda: None)
    missing = client.post("/orchestrate/runs", json={"project_id": "beef1234", "task": "Needs key"})
    assert missing.status_code == 503
