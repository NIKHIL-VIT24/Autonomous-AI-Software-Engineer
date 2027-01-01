"""P4.1 regression tests: pytest sandbox routing, orchestrator locking & compose volumes."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    ai_client,
    auto_repair,
    main,
    orchestrator,
    project_store,
    sandbox,
    unit_test_generator,
)


def _make_project(tmp_path: Path, name: str = "iso_proj_abcd1234") -> Path:
    project_dir = tmp_path / "generated_projects" / name
    tests_dir = project_dir / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    return project_dir


def test_auto_repair_routes_pytest_through_docker_when_available(tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path)
    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "docker")
    monkeypatch.setattr(sandbox, "is_docker_available", lambda: True)
    monkeypatch.setattr(sandbox.shutil, "which", lambda _name: "docker")
    monkeypatch.setattr(auto_repair.subprocess, "run", fake_run)

    result = auto_repair.run_project_tests(project_dir)

    assert result["status"] == "passed"
    assert result["isolation_mode"] == "docker"
    assert result["sandboxed"] is True
    assert result["isolation_warning"] is None
    assert observed["command"][0] == "docker"
    assert "--network=none" in observed["command"]
    assert "/workspace/tests/test_ok.py" in observed["command"]
    assert observed["kwargs"]["cwd"] is None


def test_auto_repair_fails_closed_when_docker_mode_required_but_unavailable(tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path)
    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "docker")
    monkeypatch.setattr(sandbox, "is_docker_available", lambda: False)

    result = auto_repair.run_project_tests(project_dir)

    assert result["status"] == "unavailable"
    assert result["sandboxed"] is False
    assert result["isolation_mode"] == "docker_required_unavailable"


def test_unit_test_generator_routes_pytest_through_docker_and_reports_fallback(tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, "iso_unit_deadbeef")
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(unit_test_generator, "GENERATED_PROJECTS_DIR", tmp_path / "generated_projects")

    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "docker")
    monkeypatch.setattr(sandbox, "is_docker_available", lambda: True)
    monkeypatch.setattr(sandbox.shutil, "which", lambda _name: "docker")
    monkeypatch.setattr(unit_test_generator.subprocess, "run", fake_run)

    docker_result = asyncio.run(unit_test_generator.run_unit_tests("deadbeef"))
    assert docker_result["isolation_mode"] == "docker"
    assert docker_result["sandboxed"] is True
    assert observed["command"][0] == "docker"
    assert "/workspace/tests/test_ok.py" in observed["command"]
    assert "--junitxml=/workspace/unit_test_report.xml" in observed["command"]

    # Docker unavailable in strict docker mode -> HTTP 503
    monkeypatch.setattr(sandbox, "is_docker_available", lambda: False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(unit_test_generator.run_unit_tests("deadbeef"))
    assert exc.value.status_code == 503

    # Auto mode fallback -> honest sandboxed=False
    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "auto")
    fallback_result = asyncio.run(unit_test_generator.run_unit_tests("deadbeef"))
    assert fallback_result["isolation_mode"] == "subprocess_fallback"
    assert fallback_result["sandboxed"] is False
    assert fallback_result["isolation_warning"]


def test_orchestrator_per_run_lock_prevents_concurrent_advance_and_stale_writes(tmp_path, monkeypatch):
    project_dir = _make_project(tmp_path, "lock_proj_cafe1234")
    runs_root = tmp_path / "orchestration_runs"
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(orchestrator, "BASE_DIR", tmp_path)
    monkeypatch.setattr(orchestrator, "GENERATED_PROJECTS_DIR", tmp_path / "generated_projects")
    monkeypatch.setattr(orchestrator, "RUNS_DIR", runs_root)
    monkeypatch.setattr(ai_client, "generate_content", lambda **kw: SimpleNamespace(text="Plan X"))

    client = TestClient(main.app)
    started = client.post("/orchestrate/runs", json={"project_id": "cafe1234", "task": "Concurrency check"})
    assert started.status_code == 200
    run_id = started.json()["run_id"]
    assert started.json()["revision"] == 1

    # Active lock blocks concurrent advance with 409.
    held_token = orchestrator._acquire_run_lock(run_id, ttl_seconds=60)
    conflict = client.post(f"/orchestrate/runs/{run_id}/advance", json={"approved": True})
    assert conflict.status_code == 409

    # Stale token cannot release or overwrite after expiration & reclaim.
    lock_file = orchestrator._lock_file(run_id)
    lock_file.write_text(json.dumps({"token": held_token, "expires_at": int(time.time()) - 10}), encoding="utf-8")
    new_token = orchestrator._acquire_run_lock(run_id, ttl_seconds=60)
    assert new_token != held_token
    assert orchestrator._release_run_lock(run_id, held_token) is False
    with pytest.raises(HTTPException) as stale_err:
        orchestrator._save_run(orchestrator._load_run(run_id), lock_token=held_token)
    assert stale_err.value.status_code == 409
    assert orchestrator._release_run_lock(run_id, new_token) is True

    # Cancellation still succeeds cleanly and releases lock afterward.
    cancelled = client.post(f"/orchestrate/runs/{run_id}/advance", json={"cancel": True})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["revision"] == 2
    assert not lock_file.exists()


def test_docker_compose_mounts_all_required_persistent_volumes():
    compose = Path("docker-compose.yml").read_text(encoding="utf-8")
    for name in (
        "documentation_backups",
        "documentation_previews",
        "optimization_backups",
        "optimization_previews",
        "repair_backups",
        "repair_previews",
        "orchestration_runs",
        "generated_projects",
    ):
        assert f"/app/{name}" in compose, f"Missing volume mount for /app/{name}"
