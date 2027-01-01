import asyncio

from fastapi import HTTPException

from backend import project_health


PROJECT_ID = "a1b2c3d4"


def canonical(source, *, status="confirmed", title="Unsafe call", project_id=PROJECT_ID):
    return {
        "project_id": project_id,
        "source": source,
        "severity": "high" if status == "confirmed" else "informational",
        "title": title,
        "description": "Observed call may be unsafe.",
        "file_path": "src/app.py",
        "line_number": 4,
        "evidence": "eval(user_input)",
        "recommendation": "Use a safe parser.",
        "status": status,
    }


def test_aggregation_collects_and_deduplicates_supported_completed_checks():
    health_checks = {
        "security": {"status": "completed", "result": {"canonical_findings": [canonical("Security Scanner")] }},
        "dependencies": {"status": "completed", "result": {"findings": [canonical("Dependency Analyzer", title="Other wording")] }},
        "testing": {"status": "completed", "result": {"findings": [canonical("Unit Testing", status="unconfirmed")] }},
        "code_review": {"status": "completed", "result": {"findings": [canonical("Code Review"), {"bad": "shape"}] }},
    }

    findings = project_health.collect_canonical_findings(PROJECT_ID, health_checks)
    confirmed = [item for item in findings if item["status"] == "confirmed"]
    unconfirmed = [item for item in findings if item["status"] == "unconfirmed"]
    assert len(confirmed) == 1
    assert set(confirmed[0]["contributing_checks"]) == {"Security Scanner", "Dependency Analyzer", "Code Review"}
    assert len(unconfirmed) == 1


def test_empty_findings_and_failed_or_unavailable_checks_are_ignored():
    checks = {
        "security": {"status": "failed", "result": {"canonical_findings": [canonical("Security Scanner")]}},
        "dependencies": {"status": "unavailable", "result": {"findings": [canonical("Dependency Analyzer")]}},
        "testing": {"status": "completed", "result": {"findings": []}},
        "code_review": {"status": "completed", "result": {"findings": [{"bad": "unvalidated"}]}},
    }
    assert project_health.collect_canonical_findings(PROJECT_ID, checks) == []


def test_wrong_project_id_and_legacy_security_shape_are_not_aggregated():
    checks = {
        "security": {"status": "completed", "result": {"findings": [canonical("legacy scanner shape")]}},
        "dependencies": {"status": "completed", "result": {"findings": [canonical("Dependency Analyzer", project_id="ffffffff")] }},
    }
    assert project_health.collect_canonical_findings(PROJECT_ID, checks) == []


async def _return(value):
    return value


async def _raise(error):
    raise error


def test_run_check_preserves_failed_and_unavailable_states():
    async def run():
        failed = await project_health.run_check("testing", _return, {"status": "failed"})
        timeout = await project_health.run_check("testing", _return, {"status": "timeout"})
        not_found = await project_health.run_check("security", _raise, HTTPException(404, "not found"))
        server_error = await project_health.run_check("review", _raise, HTTPException(502, "AI failed"))
        return failed, timeout, not_found, server_error

    failed, timeout, not_found, server_error = asyncio.run(run())
    assert failed["status"] == "failed"
    assert timeout["status"] == "unavailable"
    assert not_found["status"] == "unavailable"
    assert server_error["status"] == "failed"


def test_project_health_preserves_existing_fields_and_recommendation_results(tmp_path, monkeypatch):
    project = tmp_path / "sample_a1b2c3d4"
    (project / "tests").mkdir(parents=True)

    monkeypatch.setattr(project_health, "normalize_project_id", lambda value: value.lower())
    monkeypatch.setattr(project_health, "find_project_folder", lambda value: project)
    monkeypatch.setattr(project_health, "resolve_project_path", lambda root, relative, **kwargs: root / relative)
    monkeypatch.setattr(project_health, "enumerate_project_files", lambda *args, **kwargs: [])

    async def review(_request):
        return {"status": "success", "findings": [canonical("Code Review")]}

    async def security(_request):
        return {"status": "completed", "findings": [], "canonical_findings": [canonical("Security Scanner")]}

    async def dependencies(_request):
        return {"status": "completed", "findings": [canonical("Dependency Analyzer")]}

    monkeypatch.setattr(project_health, "review_project", review)
    monkeypatch.setattr(project_health, "security_scan", security)
    monkeypatch.setattr(project_health, "analyze_project_dependencies", dependencies)
    monkeypatch.setattr(project_health, "generate_recommendations", lambda checks: [{
        "priority": "Low", "issue": "Example", "why_it_matters": "Context",
        "recommended_solution": "Review it", "expected_benefit": "Clarity",
    }])

    response = asyncio.run(project_health.project_health(
        project_health.ProjectHealthRequest(project_id=PROJECT_ID)
    ))
    assert response["status"] == "completed"
    assert response["project_id"] == PROJECT_ID
    assert response["project_name"] == project.name
    assert response["health_checks"]["optimization"]["status"] == "not_run"
    assert response["health_checks"]["testing"]["status"] == "not_run"
    assert response["recommendation_status"] == "completed"
    assert response["recommendations"][0]["issue"] == "Example"
    assert len(response["findings"]) == 1
    assert set(response) >= {
        "status", "project_id", "project_name", "health_checks", "findings",
        "recommendations", "recommendation_status", "recommendation_error",
        "read_only", "message",
    }

