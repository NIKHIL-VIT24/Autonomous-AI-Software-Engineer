import pytest

from backend.findings import deduplicate_findings, normalize_finding


BASE = {
    "project_id": "A1B2C3D4",
    "source": "Security Scanner",
    "severity": "High",
    "title": "Unsafe eval",
    "description": "Dynamic evaluation may execute untrusted input.",
    "file_path": "./src\\app.py",
    "line_number": 12,
    "evidence": " eval(user_input) ",
    "recommendation": "Use a safe parser.",
    "status": "confirmed",
}


def test_valid_finding_normalizes_fields_and_defaults_contributing_check():
    finding = normalize_finding(BASE)
    assert finding["project_id"] == "a1b2c3d4"
    assert finding["severity"] == "high"
    assert finding["status"] == "confirmed"
    assert finding["file_path"] == "src/app.py"
    assert finding["contributing_checks"] == ["Security Scanner"]
    assert finding["evidence"] == [" eval(user_input) "]


@pytest.mark.parametrize("patch", [
    {"project_id": "../escape"},
    {"severity": "urgent"},
    {"status": "fixed"},
    {"title": "  "},
    {"line_number": 0},
    {"line_number": True},
    {"confidence": 1.1},
    {"file_path": "a.py", "package_name": "pkg"},
    {"contributing_checks": ["ok", 3]},
])
def test_invalid_fields_are_rejected(patch):
    with pytest.raises(ValueError):
        normalize_finding({**BASE, **patch})


def test_normalization_and_stable_id():
    first = normalize_finding(BASE)
    second = normalize_finding({**BASE, "project_id": "a1b2c3d4", "severity": "HIGH"})
    assert first["finding_id"] == second["finding_id"]
    assert normalize_finding({**BASE, "evidence": "different"})["finding_id"] != first["finding_id"]


def test_duplicate_requires_matching_normalized_evidence_and_location():
    duplicate = {
        **BASE,
        "source": "Code Review",
        "title": "Potentially dangerous call",
        "description": "The call may be unsafe.",
        "evidence": "eval(user_input)",
        "file_path": "src/app.py",
        "contributing_checks": ["Code Review"],
    }
    result = deduplicate_findings([BASE, duplicate])
    assert len(result) == 1
    assert result[0]["contributing_checks"] == ["Security Scanner", "Code Review"]
    assert result[0]["evidence"] == [" eval(user_input) ", "eval(user_input)"]


def test_different_evidence_or_location_is_not_merged():
    result = deduplicate_findings([
        BASE,
        {**BASE, "evidence": "eval(other_input)"},
        {**BASE, "line_number": 13},
        {**BASE, "file_path": "src/other.py"},
    ])
    assert len(result) == 4


def test_findings_without_evidence_are_not_merged():
    item = {**BASE, "evidence": None}
    result = deduplicate_findings([item, {**item, "source": "Code Review"}])
    assert len(result) == 2


def test_merging_preserves_evidence_checks_and_strongest_severity():
    result = deduplicate_findings([
        {**BASE, "severity": "low", "evidence": ["eval(user_input)", {"line": "12"}]},
        {**BASE, "source": "Code Review", "severity": "critical", "evidence": [{"line": "12"}, "eval(user_input)"], "contributing_checks": ["Code Review", "Security Scanner"]},
    ])
    assert len(result) == 1
    assert result[0]["severity"] == "critical"
    assert len(result[0]["evidence"]) == 2
    assert result[0]["contributing_checks"] == ["Security Scanner", "Code Review"]


