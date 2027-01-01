import ast
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .code_optimizer import GENERATED_PROJECTS_DIR
from .findings import deduplicate_findings
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
)


router = APIRouter(tags=["AI Security Scanner"])

PYTHON_SUFFIXES = {".py"}
JS_TS_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
ALL_SCAN_SUFFIXES = PYTHON_SUFFIXES | JS_TS_SUFFIXES
MAX_SCAN_FILE_BYTES = 512_000
SECRET_NAME_RE = re.compile(r"(api[_-]?key|secret[_-]?key|password|access[_-]?token|auth[_-]?token)", re.IGNORECASE)

JS_TS_PATTERNS = [
    {
        "name": "Use of eval() in JavaScript/TypeScript",
        "pattern": r"\beval\s*\(",
        "severity": "High",
        "status": "unconfirmed",
        "recommendation": "Avoid eval(). Use structured parsing or safe alternatives.",
    },
    {
        "name": "Dynamic code execution via new Function()",
        "pattern": r"\bnew\s+Function\s*\(",
        "severity": "High",
        "status": "unconfirmed",
        "recommendation": "Avoid dynamically constructing functions from strings.",
    },
    {
        "name": "Potential XSS via dangerouslySetInnerHTML",
        "pattern": r"\bdangerouslySetInnerHTML\b",
        "severity": "Medium",
        "status": "unconfirmed",
        "recommendation": "Sanitize untrusted HTML with a trusted sanitizer (e.g., DOMPurify) or render plain text.",
    },
    {
        "name": "Potential XSS via direct innerHTML assignment",
        "pattern": r"\.innerHTML\s*=",
        "severity": "Medium",
        "status": "unconfirmed",
        "recommendation": "Prefer textContent or sanitized DOM APIs instead of innerHTML.",
    },
    {
        "name": "Potential command injection via child_process.exec",
        "pattern": r"\bchild_process\s*\.\s*exec\s*\(|\bexecSync\s*\(",
        "severity": "High",
        "status": "unconfirmed",
        "recommendation": "Use execFile/spawn with argument arrays instead of shell command strings.",
    },
    {
        "name": "Disabled TLS verification (rejectUnauthorized: false)",
        "pattern": r"rejectUnauthorized\s*:\s*false",
        "severity": "Medium",
        "status": "confirmed",
        "recommendation": "Keep TLS certificate verification enabled in production.",
    },
    {
        "name": "Possible hardcoded secret in JavaScript/TypeScript",
        "pattern": r"""(?i)(api[_-]?key|secret[_-]?key|password|access[_-]?token)\s*[:=]\s*["'][^"']{8,}["']""",
        "severity": "High",
        "status": "unconfirmed",
        "recommendation": "Move secrets into environment variables or a secret manager.",
    },
]


class SecurityScanRequest(BaseModel):
    project_id: str = Field(..., min_length=1)


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return None


def _is_unsafe_sql_arg(arg: ast.AST) -> bool:
    if isinstance(arg, ast.JoinedStr):
        return True
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format":
        return True
    if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)):
        return True
    return False


def _scan_python_ast(content: str, display_path: str) -> list[dict]:
    findings: list[dict] = []
    try:
        tree = ast.parse(content)
    except SyntaxError as error:
        findings.append({
            "file": display_path,
            "line": error.lineno or 1,
            "issue": "Python syntax error",
            "severity": "Low",
            "status": "confirmed",
            "analyzer": "python-ast",
            "recommendation": "Fix the syntax error before running the project.",
        })
        return findings

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node.func) or ""
            lineno = getattr(node, "lineno", 1)

            if name == "eval":
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": "Use of eval()", "severity": "High",
                    "status": "confirmed", "analyzer": "python-ast",
                    "recommendation": "Avoid eval(). Use ast.literal_eval() or safe parsing.",
                })
            elif name == "exec":
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": "Use of exec()", "severity": "High",
                    "status": "confirmed", "analyzer": "python-ast",
                    "recommendation": "Avoid executing dynamically supplied code.",
                })
            elif name in {"pickle.load", "pickle.loads"}:
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": "Unsafe pickle deserialization", "severity": "High",
                    "status": "confirmed", "analyzer": "python-ast",
                    "recommendation": "Never deserialize untrusted data with pickle.",
                })
            elif name == "os.system":
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": "Potential shell command injection (os.system)", "severity": "High",
                    "status": "confirmed", "analyzer": "python-ast",
                    "recommendation": "Use subprocess.run() with an argument list and shell=False.",
                })
            elif name in {"subprocess.run", "subprocess.call", "subprocess.Popen", "subprocess.check_output"}:
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        findings.append({
                            "file": display_path, "line": lineno,
                            "issue": "Potential shell command injection", "severity": "High",
                            "status": "confirmed", "analyzer": "python-ast",
                            "recommendation": "Use shell=False with an explicit argument list.",
                        })
            elif name == "yaml.load":
                has_safe_loader = any(
                    kw.arg == "Loader" and "Safe" in (_call_name(kw.value) or "")
                    for kw in node.keywords
                )
                if not has_safe_loader:
                    findings.append({
                        "file": display_path, "line": lineno,
                        "issue": "Unsafe yaml.load() without SafeLoader", "severity": "High",
                        "status": "confirmed", "analyzer": "python-ast",
                        "recommendation": "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.",
                    })
            elif name in {"hashlib.md5", "hashlib.sha1"}:
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": f"Weak hash algorithm ({name})", "severity": "Low",
                    "status": "unconfirmed", "analyzer": "python-ast",
                    "recommendation": "Use SHA-256 or stronger for security-sensitive hashing.",
                })
            elif name.endswith((".execute", ".executemany")) and node.args and _is_unsafe_sql_arg(node.args[0]):
                findings.append({
                    "file": display_path, "line": lineno,
                    "issue": "SQL query string formatting", "severity": "High",
                    "status": "confirmed", "analyzer": "python-ast",
                    "recommendation": "Use parameterized SQL queries instead of string formatting.",
                })
            for kw in node.keywords:
                if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    findings.append({
                        "file": display_path, "line": lineno,
                        "issue": "Disabled SSL certificate verification", "severity": "Medium",
                        "status": "confirmed", "analyzer": "python-ast",
                        "recommendation": "Keep SSL certificate verification enabled.",
                    })

        elif isinstance(node, ast.Assign):
            if (
                isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and len(node.value.value) >= 8
            ):
                for target in node.targets:
                    if isinstance(target, ast.Name) and SECRET_NAME_RE.search(target.id):
                        findings.append({
                            "file": display_path,
                            "line": getattr(node, "lineno", 1),
                            "issue": "Hardcoded API key or secret",
                            "severity": "High",
                            "status": "unconfirmed",
                            "analyzer": "python-ast",
                            "recommendation": "Move secrets into environment variables.",
                        })
    return findings


def _scan_js_ts_file(content: str, display_path: str) -> list[dict]:
    findings: list[dict] = []
    for rule in JS_TS_PATTERNS:
        for match in re.finditer(rule["pattern"], content):
            line_number = content.count("\n", 0, match.start()) + 1
            findings.append({
                "file": display_path,
                "line": line_number,
                "issue": rule["name"],
                "severity": rule["severity"],
                "status": rule["status"],
                "analyzer": "js-ts-pattern",
                "recommendation": rule["recommendation"],
            })
    return findings


def scan_python_file(file_path: Path, display_path: str | None = None):
    """Backward-compatible helper returning structured findings for one Python file."""
    label = display_path or file_path.name
    try:
        content = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    return _scan_python_ast(content, label)


@router.post("/security-scan")
async def security_scan(request: SecurityScanRequest):
    project_id = normalize_project_id(request.project_id)
    project_path = resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)
    source_files = enumerate_project_files(project_path, suffixes=ALL_SCAN_SUFFIXES)

    if not source_files:
        raise HTTPException(
            status_code=404,
            detail="No supported Python, JavaScript, or TypeScript files found in this project.",
        )

    findings = []
    canonical_findings = []
    languages_scanned: set[str] = set()
    files_skipped_oversized = 0

    for file_path in source_files:
        relative_path = file_path.relative_to(project_path).as_posix()
        try:
            if file_path.stat().st_size > MAX_SCAN_FILE_BYTES:
                files_skipped_oversized += 1
                continue
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        source_lines = content.splitlines()
        suffix = file_path.suffix.casefold()
        if suffix in PYTHON_SUFFIXES:
            languages_scanned.add("python")
            file_findings = _scan_python_ast(content, relative_path)
        elif suffix in JS_TS_SUFFIXES:
            languages_scanned.add("javascript/typescript")
            file_findings = _scan_js_ts_file(content, relative_path)
        else:
            continue

        findings.extend(file_findings)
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
                "description": f"{item['issue']} (detected via {item.get('analyzer', 'static-check')})",
                "file_path": relative_path,
                "line_number": line_number,
                "evidence": evidence,
                "recommendation": item["recommendation"],
                "status": item.get("status", "unconfirmed"),
            })

    high = sum(item["severity"] == "High" for item in findings)
    medium = sum(item["severity"] == "Medium" for item in findings)
    low = sum(item["severity"] == "Low" for item in findings)

    return {
        "status": "completed",
        "project_id": project_id,
        "files_scanned": len(source_files),
        "files_skipped_oversized": files_skipped_oversized,
        "languages_scanned": sorted(languages_scanned),
        "total_issues": len(findings),
        "high": high,
        "medium": medium,
        "low": low,
        "findings": findings,
        "canonical_findings": deduplicate_findings(canonical_findings),
        "message": (
            "Security scan completed. Issues were found."
            if findings
            else "Security scan completed. No issues were detected by the configured checks."
        ),
    }
