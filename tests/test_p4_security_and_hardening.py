"""P4 tests: execution isolation, hardened optimizer, multi-manifest deps, AST/JS security."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    ai_client,
    code_optimizer,
    dependency_analyzer,
    main,
    project_store,
    sandbox,
    security_scanner,
)


def test_docker_command_enforces_hardened_isolation_flags(tmp_path):
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    cmd = sandbox.build_docker_command(project_dir, ["python", "-B", "/workspace/main.py"])

    assert "--rm" in cmd
    assert "--network=none" in cmd
    assert "--read-only" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert "65534:65534" in cmd
    assert any(flag.startswith("--memory=") for flag in cmd)
    assert any(flag.startswith("--cpus=") for flag in cmd)
    assert any(flag.startswith("--pids-limit=") for flag in cmd)


def test_sandbox_fallback_never_claims_subprocess_is_sandboxed(tmp_path, monkeypatch):
    sandbox.reset_docker_cache()
    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "auto")
    monkeypatch.setattr(sandbox, "is_docker_available", lambda: False)

    status = sandbox.get_isolation_status()
    assert status["sandboxed"] is False
    assert status["active_isolation_mode"] == "subprocess_fallback"
    assert status["warning"]

    plan = sandbox.build_execution_plan(tmp_path, ["python", "main.py"])
    assert plan["sandboxed"] is False
    assert plan["isolation_mode"] == "subprocess_fallback"

    monkeypatch.setenv("DEVPILOT_SANDBOX_MODE", "docker")
    with pytest.raises(RuntimeError, match="Docker is unavailable"):
        sandbox.build_execution_plan(tmp_path, ["python", "main.py"])


def test_readiness_endpoint_reports_storage_ai_and_isolation():
    client = TestClient(main.app)
    resp = client.get("/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert "storage_ready" in data
    assert "ai" in data
    assert "isolation" in data
    assert isinstance(data["isolation"]["sandboxed"], bool)


def test_optimizer_nested_paths_persistence_hash_check_and_rollback(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    previews_root = tmp_path / "optimization_previews"
    backups_root = tmp_path / "optimization_backups"
    project_dir = projects_root / "opt_demo_cafe1234"
    nested = project_dir / "src" / "helper.py"
    nested.parent.mkdir(parents=True)
    nested.write_bytes(b"def f(items):\n    out = []\n    for x in items:\n        out.append(x * 2)\n    return out\n")

    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(code_optimizer, "BASE_DIR", tmp_path)
    monkeypatch.setattr(code_optimizer, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(code_optimizer, "OPT_PREVIEWS_DIR", previews_root)
    monkeypatch.setattr(code_optimizer, "OPT_BACKUPS_DIR", backups_root)
    monkeypatch.setattr(
        code_optimizer,
        "run_project_tests",
        lambda _dir: {"status": "unavailable", "return_code": None, "timed_out": False, "message": "No tests."},
    )

    optimized_src = "def f(items):\n    return [x * 2 for x in items]\n"
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kw: SimpleNamespace(
            text=json.dumps({
                "analysis": "Replaced append loop with list comprehension.",
                "optimized_files": {"src/helper.py": optimized_src},
            })
        ),
    )

    preview = asyncio.run(
        code_optimizer.generate_optimization(code_optimizer.OptimizationRequest(project_id="cafe1234"))
    )
    assert preview["status"] == "preview_ready"
    assert "src/helper.py" in preview["files_changed"]
    assert preview["preview"]["src/helper.py"]["metrics"]["line_delta"] < 0
    opt_id = preview["opt_id"]

    # Simulate backend restart by clearing in-memory cache.
    code_optimizer.pending_optimizations.clear()

    # External edit blocks apply with 409.
    original_bytes = nested.read_bytes()
    nested.write_bytes(b"# external edit\n")
    with pytest.raises(HTTPException) as conflict:
        asyncio.run(
            code_optimizer.apply_optimization(
                code_optimizer.ApplyOptimizationRequest(project_id="cafe1234", approved=True, opt_id=opt_id)
            )
        )
    assert conflict.value.status_code == 409

    # Restore exact original bytes -> apply succeeds with backup & verification.
    nested.write_bytes(original_bytes)
    applied = asyncio.run(
        code_optimizer.apply_optimization(
            code_optimizer.ApplyOptimizationRequest(project_id="cafe1234", approved=True, opt_id=opt_id)
        )
    )
    assert applied["status"] == "success"
    assert "verification" in applied
    assert nested.read_text(encoding="utf-8") == optimized_src

    # Rollback restores exact original bytes.
    rolled_back = asyncio.run(
        code_optimizer.rollback_optimization(
            code_optimizer.RollbackOptimizationRequest(project_id="cafe1234", opt_id=opt_id)
        )
    )
    assert rolled_back["status"] == "success"
    assert nested.read_bytes() == original_bytes


def test_optimizer_rejects_traversal_and_test_files():
    with pytest.raises(ValueError):
        code_optimizer.validate_optimized_files({"../escape.py": "x = 1\n"})
    with pytest.raises(ValueError):
        code_optimizer.validate_optimized_files({"tests/test_app.py": "def test_x(): pass\n"})


def test_dependency_analyzer_parses_pyproject_and_package_json_and_osv_severity(tmp_path, monkeypatch):
    project_dir = tmp_path / "poly_demo_feed1234"
    project_dir.mkdir()
    (project_dir / "pyproject.toml").write_text(
        '[project]\ndependencies = ["requests==2.19.0"]\n',
        encoding="utf-8",
    )
    (project_dir / "package.json").write_text(
        json.dumps({"dependencies": {"lodash": "4.17.15"}}),
        encoding="utf-8",
    )

    monkeypatch.setattr(dependency_analyzer, "check_pypi", lambda name: {"latest_version": "2.32.3", "status": "checked"})
    monkeypatch.setattr(dependency_analyzer, "check_npm", lambda name: {"latest_version": "4.17.21", "status": "checked"})
    monkeypatch.setattr(
        dependency_analyzer,
        "fetch_json",
        lambda url, payload=None: {
            "vulns": [{
                "id": "GHSA-test-1234",
                "summary": "Prototype pollution vulnerability",
                "database_specific": {"severity": "HIGH"},
            }]
        },
    )
    monkeypatch.setattr(dependency_analyzer, "normalize_project_id", lambda v: v.lower())
    monkeypatch.setattr(dependency_analyzer, "get_project_directory", lambda v: project_dir)

    result = asyncio.run(
        dependency_analyzer.analyze_project_dependencies(
            dependency_analyzer.DependencyAnalysisRequest(project_id="feed1234")
        )
    )
    assert set(result["manifests_found"]) == {"pyproject.toml", "package.json"}
    assert result["total_declared"] == 2
    assert any(d["ecosystem"] == "PyPI" and d["outdated"] is True for d in result["declared_dependencies"])
    assert any(d["ecosystem"] == "npm" and d["outdated"] is True for d in result["declared_dependencies"])
    assert all(f["severity"] == "high" and f["status"] == "confirmed" for f in result["findings"])


def test_security_scanner_uses_python_ast_and_js_ts_scanning_with_relative_paths(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / "sec_demo_abcd1234"
    (project_dir / "pkg").mkdir(parents=True)
    (project_dir / "pkg" / "bad.py").write_text(
        "import pickle, yaml, subprocess\n"
        "eval('1+1')\n"
        "pickle.loads(b'')\n"
        "yaml.load('a: 1')\n"
        "subprocess.run('ls', shell=True)\n"
        "API_KEY = 'hardcoded-secret-value'\n",
        encoding="utf-8",
    )
    (project_dir / "web").mkdir(parents=True)
    (project_dir / "web" / "view.tsx").write_text(
        "export const X = ({ html }) => <div dangerouslySetInnerHTML={{ __html: html }} />;\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(security_scanner, "GENERATED_PROJECTS_DIR", projects_root)

    result = asyncio.run(security_scanner.security_scan(security_scanner.SecurityScanRequest(project_id="abcd1234")))
    assert set(result["languages_scanned"]) == {"python", "javascript/typescript"}
    assert any(f["file"] == "pkg/bad.py" for f in result["findings"])
    assert any(f["file"] == "web/view.tsx" for f in result["findings"])

    confirmed_titles = {f["title"] for f in result["canonical_findings"] if f["status"] == "confirmed"}
    unconfirmed_titles = {f["title"] for f in result["canonical_findings"] if f["status"] == "unconfirmed"}
    assert "Use of eval()" in confirmed_titles
    assert "Unsafe yaml.load() without SafeLoader" in confirmed_titles
    assert "Potential XSS via dangerouslySetInnerHTML" in unconfirmed_titles
