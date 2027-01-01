import asyncio
from pathlib import Path
from types import SimpleNamespace

from backend import code_review, dependency_analyzer, security_scanner, unit_test_generator


def test_code_review_response_has_empty_canonical_list_for_prose_report(tmp_path, monkeypatch):
    project = tmp_path / "demo_a1b2c3d4"
    project.mkdir()
    (project / "main.py").write_text("print('hello')\n", encoding="utf-8")
    monkeypatch.setattr(code_review, "normalize_project_id", lambda value: value.lower())
    monkeypatch.setattr(code_review, "find_project", lambda value: project)
    from backend import ai_client

    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kwargs: SimpleNamespace(text="A prose review without structured evidence."),
    )

    result = asyncio.run(code_review.review_project(code_review.CodeReviewRequest(project_id="a1b2c3d4")))
    assert result["review"].startswith("A prose review")
    assert result["findings"] == []


def test_security_response_keeps_legacy_findings_and_adds_canonical_with_source_evidence(tmp_path, monkeypatch):
    project = tmp_path / "demo_a1b2c3d4"
    project.mkdir()
    source = project / "app.py"
    source.write_text("result = eval(user_input)\n", encoding="utf-8")
    monkeypatch.setattr(security_scanner, "normalize_project_id", lambda value: value.lower())
    monkeypatch.setattr(security_scanner, "resolve_project_directory", lambda *args: project)
    monkeypatch.setattr(security_scanner, "enumerate_project_files", lambda *args, **kwargs: [source])

    result = asyncio.run(security_scanner.security_scan(security_scanner.SecurityScanRequest(project_id="a1b2c3d4")))
    assert result["findings"][0]["severity"] == "High"
    finding = result["canonical_findings"][0]
    assert finding["file_path"] == "app.py"
    assert finding["line_number"] == 1
    assert finding["evidence"] == ["result = eval(user_input)"]
    assert finding["severity"] == "high"


def test_dependency_response_adds_only_confirmed_check_results(monkeypatch, tmp_path):
    monkeypatch.setattr(dependency_analyzer, "normalize_project_id", lambda value: value.lower())
    monkeypatch.setattr(dependency_analyzer, "get_project_directory", lambda value: tmp_path)
    monkeypatch.setattr(
        dependency_analyzer,
        "analyze_dependencies",
        lambda path: (
            [{"name": "safe-lib", "vulnerability_check": {"status": "check_unavailable", "vulnerabilities": []}}],
            [{"name": "new-lib", "import_name": "new_lib", "status": "not_declared"}],
        ),
    )

    result = asyncio.run(dependency_analyzer.analyze_project_dependencies(
        dependency_analyzer.DependencyAnalysisRequest(project_id="a1b2c3d4")
    ))
    assert len(result["findings"]) == 1
    assert result["findings"][0]["package_name"] == "new-lib"
    assert result["findings"][0]["status"] == "confirmed"
    assert result["findings"][0]["severity"] == "informational"


def test_test_failure_requires_concrete_junit_output(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text(
        '<testsuite><testcase classname="tests.test_math" name="test_add">'
        '<failure message="assert 1 == 2">expected 2</failure></testcase>'
        '<testcase classname="tests.test_math" name="test_empty">'
        '<failure/></testcase></testsuite>',
        encoding="utf-8",
    )
    findings = unit_test_generator.parse_actionable_test_findings(report, "a1b2c3d4")
    assert len(findings) == 1
    assert findings[0]["status"] == "unconfirmed"
    assert findings[0]["evidence"] == ["assert 1 == 2\nexpected 2"]
    assert findings[0]["location"] == "tests.test_math::test_add"


def test_no_junit_report_means_no_test_findings(tmp_path):
    assert unit_test_generator.parse_actionable_test_findings(tmp_path / "missing.xml", "a1b2c3d4") == []
