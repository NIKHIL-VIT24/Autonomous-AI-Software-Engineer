
import ast
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .code_optimizer import GENERATED_PROJECTS_DIR
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
)
from .findings import deduplicate_findings


router = APIRouter(tags=["AI Security Scanner"])


class SecurityScanRequest(BaseModel):
    project_id: str = Field(..., min_length=1)


DANGEROUS_PATTERNS = [
    {
        "name": "Hardcoded API key or secret",
        "pattern": r"""(?i)(api[_-]?key|secret[_-]?key|password|access[_-]?token)\s*=\s*["'][^"']{8,}["']""",
        "severity": "High",
        "recommendation": "Move secrets into environment variables."
    },
    {
        "name": "Use of eval()",
        "pattern": r"\beval\s*\(",
        "severity": "High",
        "recommendation": "Avoid eval(). Use safer parsing methods."
    },
    {
        "name": "Use of exec()",
        "pattern": r"\bexec\s*\(",
        "severity": "High",
        "recommendation": "Avoid executing dynamically supplied code."
    },
    {
        "name": "Unsafe pickle deserialization",
        "pattern": r"pickle\.loads?\s*\(",
        "severity": "High",
        "recommendation": "Never deserialize untrusted data with pickle."
    },
    {
        "name": "SQL query string formatting",
        "pattern": r"""(?i)(execute|executemany)\s*\(\s*f["']""",
        "severity": "High",
        "recommendation": "Use parameterized SQL queries."
    },
    {
        "name": "Disabled SSL certificate verification",
        "pattern": r"verify\s*=\s*False",
        "severity": "Medium",
        "recommendation": "Enable SSL certificate verification."
    },
    {
        "name": "Potential shell command injection",
        "pattern": r"subprocess\.(run|call|Popen)\s*\([^)]*shell\s*=\s*True",
        "severity": "High",
        "recommendation": "Avoid shell=True with untrusted input."
    }
]


def scan_python_file(file_path: Path):
    findings = []

    try:
        content = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return findings

    for rule in DANGEROUS_PATTERNS:
        for match in re.finditer(rule["pattern"], content):
            line_number = content.count("\n", 0, match.start()) + 1

            findings.append({
                "file": str(file_path.name),
                "line": line_number,
                "issue": rule["name"],
                "severity": rule["severity"],
                "recommendation": rule["recommendation"]
            })

    try:
        ast.parse(content)
    except SyntaxError as error:
        findings.append({
            "file": file_path.name,
            "line": error.lineno or 1,
            "issue": "Python syntax error",
            "severity": "Low",
            "recommendation": "Fix the syntax error before running the project."
        })

    return findings


@router.post("/security-scan")
async def security_scan(request: SecurityScanRequest):

    project_id = normalize_project_id(request.project_id)
    project_path = resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)
    python_files = enumerate_project_files(project_path, suffixes={".py"})

    if not python_files:
        raise HTTPException(
            status_code=404,
            detail="No Python files found in this project."
        )

    findings = []
    canonical_findings = []

    for file_path in python_files:
        file_findings = scan_python_file(file_path)
        findings.extend(file_findings)
        relative_path = file_path.relative_to(project_path).as_posix()
        try:
            source_lines = file_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            source_lines = []
        for item in file_findings:
            line_number = item.get("line")
            evidence = (
                source_lines[line_number - 1]
                if isinstance(line_number, int) and 1 <= line_number <= len(source_lines)
                else None
            )
            if evidence is None:
                continue
            canonical_findings.append({
                "project_id": project_id,
                "source": "Security Scanner",
                "severity": item["severity"],
                "title": item["issue"],
                "description": item["issue"],
                "file_path": relative_path,
                "line_number": line_number,
                "evidence": evidence,
                "recommendation": item["recommendation"],
                "status": "confirmed",
            })

    high = sum(item["severity"] == "High" for item in findings)
    medium = sum(item["severity"] == "Medium" for item in findings)
    low = sum(item["severity"] == "Low" for item in findings)

    return {
        "status": "completed",
        "project_id": project_id,
        "files_scanned": len(python_files),
        "total_issues": len(findings),
        "high": high,
        "medium": medium,
        "low": low,
        "findings": findings,
        # Preserve the legacy `findings` response shape above. Canonical
        # findings are additive to avoid changing existing clients.
        "canonical_findings": deduplicate_findings(canonical_findings),
        "message": (
            "Security scan completed. Issues were found."
            if findings
            else "Security scan completed. No issues were detected by the configured checks."
        )
    }
