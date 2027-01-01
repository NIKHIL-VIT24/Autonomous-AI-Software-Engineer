
import asyncio
import os
import re
import sys
import ast
import json
import subprocess
import xml.etree.ElementTree as ET

from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from google.genai import types
from . import ai_client
from .auto_repair import is_protected_test_path
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
    safe_subprocess_env,
)
from .findings import deduplicate_findings
from .sandbox import build_execution_plan
from .security_utils import redact_secrets, safe_error_detail, safe_log_error


# ==========================================
# 1. CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"

router = APIRouter()

unit_test_router = router

PYTEST_TIMEOUT = 30


# ==========================================
# 2. REQUEST MODEL
# ==========================================

class UnitTestRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=100)


# ==========================================
# 3. PROJECT HELPERS
# ==========================================

def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)


IGNORED_SOURCE_DIRS = {
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".git",
    ".pytest_cache",
    "node_modules",
}


class UnitTestGenerationError(Exception):
    """Structured, user-safe failure during unit test generation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "unit_test_generation_failed",
        status_code: int = 422,
        ai_error: str | None = None,
        fallback_status: str = "not_applicable",
        fallback_reason: str | None = None,
        existing_test_diagnostics: list[dict] | None = None,
        source_diagnostics: list[dict] | None = None,
    ):
        super().__init__(message)
        self.message = redact_secrets(message)
        self.code = code
        self.status_code = status_code
        self.ai_error = redact_secrets(ai_error) if ai_error else None
        self.fallback_status = fallback_status
        self.fallback_reason = redact_secrets(fallback_reason) if fallback_reason else None
        self.existing_test_diagnostics = existing_test_diagnostics or []
        self.source_diagnostics = source_diagnostics or []

    def to_detail(self) -> dict:
        detail = {
            "code": self.code,
            "message": self.message,
            "fallback_status": self.fallback_status,
        }
        if self.ai_error:
            detail["ai_error"] = self.ai_error
        if self.fallback_reason:
            detail["fallback_reason"] = self.fallback_reason
        if self.existing_test_diagnostics:
            detail["existing_test_diagnostics"] = self.existing_test_diagnostics
        if self.source_diagnostics:
            detail["source_diagnostics"] = self.source_diagnostics
        return detail


def inspect_existing_test_files(project_dir: Path) -> list[dict]:
    """Read-only diagnostic check for malformed existing protected test files."""
    root = project_dir.resolve()
    diagnostics = []

    for file_path in enumerate_project_files(root, suffixes={".py"}):
        rel = file_path.relative_to(root)
        if any(part in IGNORED_SOURCE_DIRS for part in rel.parts):
            continue
        rel_posix = rel.as_posix()
        if not is_protected_test_path(rel_posix):
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            diagnostics.append({
                "path": rel_posix,
                "status": "unreadable",
                "message": redact_secrets(f"Could not read test file: {type(error).__name__}"),
            })
            continue
        try:
            ast.parse(content)
        except SyntaxError as error:
            diagnostics.append({
                "path": rel_posix,
                "status": "invalid_syntax",
                "line": error.lineno,
                "message": redact_secrets(f"Invalid Python syntax at line {error.lineno}: {error.msg}"),
            })

    return diagnostics


def collect_project_sources(project_dir: Path) -> tuple[str, list[dict]]:
    """Collect valid non-test Python sources and report syntax diagnostics."""
    root = project_dir.resolve()
    source_files = []
    source_diagnostics = []

    for file_path in enumerate_project_files(root, suffixes={".py"}):
        rel = file_path.relative_to(root)
        if any(part in IGNORED_SOURCE_DIRS for part in rel.parts):
            continue

        rel_posix = rel.as_posix()
        if is_protected_test_path(rel_posix):
            continue

        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        try:
            ast.parse(content)
        except SyntaxError as error:
            source_diagnostics.append({
                "path": rel_posix,
                "status": "invalid_syntax",
                "line": error.lineno,
                "message": redact_secrets(f"Invalid Python syntax at line {error.lineno}: {error.msg}"),
            })
            continue

        source_files.append(f"--- FILE: {rel_posix} ---\n{content}")

    return "\n\n".join(source_files), source_diagnostics


def read_project_source(project_dir: Path) -> str:
    source_code, source_diagnostics = collect_project_sources(project_dir)
    if not source_code:
        if source_diagnostics:
            raise UnitTestGenerationError(
                "No valid Python source files are available for test generation.",
                code="invalid_application_source",
                source_diagnostics=source_diagnostics,
            )
        raise UnitTestGenerationError(
            "No Python source files found in this project.",
            code="no_python_source_files",
        )
    return source_code


# ==========================================
# 4. GEMINI TEST GENERATION
# ==========================================

def extract_json_response(response_text: str) -> dict:

    cleaned = response_text.strip()

    cleaned = re.sub(
        r"^```(?:json)?\s*",
        "",
        cleaned
    )

    cleaned = re.sub(
        r"\s*```$",
        "",
        cleaned
    )

    try:
        return json.loads(cleaned)

    except json.JSONDecodeError:

        start = cleaned.find("{")
        end = cleaned.rfind("}")

        if start == -1 or end == -1:
            raise ValueError(
                "Gemini did not return valid JSON."
            )

        try:
            return json.loads(
                cleaned[start:end + 1]
            )

        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid JSON returned by Gemini: {error}"
            )


def generate_test_content(source_code: str) -> dict:

    prompt = f"""
You are an expert Python software testing engineer.

Generate reliable pytest unit tests for the supplied Python project.

IMPORTANT RULES:

1. Return ONLY valid JSON.
2. Do not use Markdown code fences.
3. Generate tests only for actual functions and classes.
4. Do not invent functions or methods.
5. Do not test interactive input() menus.
6. Do not execute the project's main.py.
7. Import classes and functions directly from their Python modules.
8. Use pytest for testing.
9. Include normal cases and relevant edge cases.
10. Every generated Python file must have valid Python syntax.
11. Avoid malformed strings and invalid function definitions.
12. Use separate test files where appropriate.
13. Test filenames must begin with test_ and end with .py.
14. Test files must be placed inside the tests directory.

Return this exact JSON structure:

{{
    "framework": "pytest",
    "summary": "Short explanation of generated tests",
    "test_files": [
        {{
            "filename": "tests/test_example.py",
            "content": "Complete Python test code"
        }}
    ]
}}

PROJECT SOURCE CODE:

{source_code}
"""

    response = ai_client.generate_content(
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2
        )
    )

    if not response.text:
        raise ValueError(
            "Gemini returned an empty response."
        )

    return extract_json_response(response.text)


# ==========================================
# 5. TEST FILE VALIDATION
# ==========================================

def validate_test_files(test_files: list) -> list:

    if not isinstance(test_files, list) or not test_files:
        raise ValueError(
            "Gemini did not generate any test files."
        )

    validated_files = []

    seen_filenames = set()

    for test_file in test_files:

        if not isinstance(test_file, dict):
            raise ValueError(
                "Invalid test file format."
            )

        filename = test_file.get("filename")
        content = test_file.get("content")

        if not isinstance(filename, str):
            raise ValueError(
                "Test filename must be a string."
            )

        if not isinstance(content, str) or not content.strip():
            raise ValueError(
                f"Test file {filename} has empty content."
            )

        filename = filename.replace("\\", "/")
        rel_path = Path(filename)

        if (
            not filename.startswith("tests/")
            or filename.startswith("/")
            or ":" in filename
            or ".." in rel_path.parts
            or any(part.startswith(".") for part in rel_path.parts)
        ):
            raise ValueError(
                f"Test file must be a safe path inside tests/: {filename}"
            )

        if not filename.endswith(".py"):
            raise ValueError(
                f"Test file must be a Python file: {filename}"
            )

        if not rel_path.name.startswith("test_"):
            raise ValueError(
                f"Test filename must start with test_: {filename}"
            )

        lower_name = filename.lower()
        if lower_name in seen_filenames:
            raise ValueError(
                f"Duplicate generated test filename: {filename}"
            )
        seen_filenames.add(lower_name)

        try:
            ast.parse(content)

        except SyntaxError as error:
            raise SyntaxError(
                f"Invalid Python syntax in {filename}: "
                f"line {error.lineno}: {error.msg}"
            )

        validated_files.append({
            "filename": filename,
            "content": content
        })

    return validated_files


# ==========================================
# 6. CALCULATOR FALLBACK
# ==========================================

def extract_file_source(
    source_code: str,
    filename: str
) -> str | None:
    """Extract a single file's source from a multi-file ``--- FILE: ... ---`` bundle.

    Returns ``None`` when the requested file is not present in a multi-file bundle
    so callers never pass bundle headers into ``ast.parse()``.
    """
    escaped_filename = re.escape(filename)

    pattern = (
        r"--- FILE: "
        + escaped_filename
        + r" ---\s*\n"
        r"(.*?)"
        r"(?=\n--- FILE: |\Z)"
    )

    match = re.search(
        pattern,
        source_code,
        flags=re.DOTALL
    )

    if match:
        return match.group(1).strip()

    if "--- FILE: " in source_code:
        return None

    return source_code


def generate_calculator_fallback(
    source_code: str
) -> tuple:

    calculator_source = extract_file_source(
        source_code,
        "calculator.py"
    )

    if not calculator_source:
        raise ValueError(
            "Fallback not applicable: calculator.py was not found in this project."
        )

    try:
        tree = ast.parse(calculator_source)
    except SyntaxError as error:
        raise ValueError(
            f"calculator.py has invalid Python syntax at line {error.lineno}: {error.msg}"
        )

    calculator_class = None

    for node in ast.walk(tree):

        if (
            isinstance(node, ast.ClassDef)
            and node.name == "Calculator"
        ):
            calculator_class = node
            break

    if calculator_class is None:
        raise ValueError(
            "Calculator class not found."
        )

    methods = {
        node.name
        for node in calculator_class.body
        if isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef)
        )
    }

    required_methods = {
        "add",
        "subtract",
        "multiply",
        "divide"
    }

    if not required_methods.issubset(methods):
        raise ValueError(
            "Required Calculator methods were not found."
        )

    test_content = '''
import pytest

from calculator import Calculator


def test_add():
    calc = Calculator()
    assert calc.add(10, 5) == 15


def test_subtract():
    calc = Calculator()
    assert calc.subtract(10, 5) == 5


def test_multiply():
    calc = Calculator()
    assert calc.multiply(10, 5) == 50


def test_divide():
    calc = Calculator()
    assert calc.divide(10, 5) == 2


def test_divide_by_zero():
    calc = Calculator()

    with pytest.raises(ValueError):
        calc.divide(10, 0)
'''

    generated = {
        "framework": "pytest",
        "summary": (
            "Generated five validated Calculator tests "
            "using the automatic fallback."
        ),
        "test_files": [
            {
                "filename": "tests/test_calculator.py",
                "content": test_content
            }
        ]
    }

    validated_files = validate_test_files(
        generated["test_files"]
    )

    return generated, validated_files


# ==========================================
# 7. GENERATE VALID TESTS
# ==========================================

def generate_valid_tests(
    source_code: str
) -> tuple:

    try:
        generated = generate_test_content(
            source_code
        )

        validated_files = validate_test_files(
            generated.get("test_files", [])
        )

        return generated, validated_files

    except ai_client.AIConfigurationError:
        raise

    except Exception as error:

        safe_log_error("AI test generation failed; trying automatic fallback", error)

        try:
            generated, validated_files = generate_calculator_fallback(
                source_code
            )
            generated["used_fallback"] = True
            generated["generation_mode"] = "fallback"
            return generated, validated_files

        except Exception as fallback_error:
            fallback_reason = str(fallback_error)
            fallback_status = (
                "not_applicable"
                if "calculator.py was not found" in fallback_reason
                or "Calculator class not found" in fallback_reason
                or "Required Calculator methods were not found" in fallback_reason
                else "failed"
            )
            raise UnitTestGenerationError(
                "AI unit test generation failed and no automatic fallback could generate tests.",
                code="unit_test_generation_failed",
                status_code=422,
                ai_error=str(error),
                fallback_status=fallback_status,
                fallback_reason=fallback_reason,
            )


# ==========================================
# 8. GENERATE UNIT TESTS ENDPOINT
# ==========================================

@router.post("/generate-unit-tests")
async def generate_unit_tests(
    request: UnitTestRequest
):

    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(
        project_id
    )

    existing_test_diagnostics = inspect_existing_test_files(project_dir)

    try:
        source_code, source_diagnostics = collect_project_sources(project_dir)
        if source_diagnostics:
            raise UnitTestGenerationError(
                "Cannot generate unit tests because one or more application source files contain invalid Python syntax.",
                code="invalid_application_source",
                status_code=422,
                source_diagnostics=source_diagnostics,
                existing_test_diagnostics=existing_test_diagnostics,
            )
        if not source_code:
            raise UnitTestGenerationError(
                "No Python source files found in this project.",
                code="no_python_source_files",
                status_code=422,
                existing_test_diagnostics=existing_test_diagnostics,
            )

        generated, test_files = await asyncio.to_thread(
            generate_valid_tests,
            source_code
        )

        tests_directory = resolve_project_path(
            project_dir,
            "tests",
            must_exist=False,
        )

        tests_directory.mkdir(
            parents=True,
            exist_ok=True
        )

        saved_files = []
        skipped_existing_files = []

        for test_file in test_files:

            relative_path = Path(
                test_file["filename"]
            )

            destination = resolve_project_path(
                project_dir,
                relative_path,
                must_exist=False,
            )
            safe_tests_directory = resolve_project_path(
                project_dir,
                "tests",
                must_exist=False,
            )

            if not destination.is_relative_to(safe_tests_directory):
                raise ValueError(
                    "Generated test file has an invalid path."
                )

            # Never overwrite existing protected test files.
            if destination.exists() or destination.is_symlink():
                skipped_existing_files.append({
                    "filename": test_file["filename"],
                    "reason": "Existing protected test file was preserved and not overwritten.",
                })
                continue

            destination.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            destination.write_text(
                test_file["content"],
                encoding="utf-8"
            )

            saved_files.append({
                "filename": test_file["filename"],
                "content": test_file["content"]
            })

        if not saved_files and skipped_existing_files:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "protected_test_file_exists",
                    "message": (
                        "Generated test file(s) already exist and were preserved. "
                        "Existing protected test files are never overwritten."
                    ),
                    "skipped_existing_files": skipped_existing_files,
                    "existing_test_diagnostics": existing_test_diagnostics,
                },
            )

        message = "Unit tests generated successfully."
        if skipped_existing_files:
            skipped_names = ", ".join(item["filename"] for item in skipped_existing_files)
            message = (
                "New unit test files generated successfully. "
                f"Existing protected test file(s) were preserved: {skipped_names}."
            )
        elif existing_test_diagnostics:
            message = (
                "Unit tests generated successfully. "
                "Note: existing malformed test file(s) were detected and left untouched."
            )

        return {
            "status": "success",
            "project_id": project_id,
            "project_name": project_dir.name,
            "framework": generated.get(
                "framework",
                "pytest"
            ),
            "generation_mode": generated.get("generation_mode", "ai"),
            "used_fallback": bool(generated.get("used_fallback", False)),
            "summary": generated.get(
                "summary",
                "Unit tests generated successfully."
            ),
            "total_files": len(saved_files),
            "test_files": saved_files,
            "skipped_existing_files": skipped_existing_files,
            "existing_test_diagnostics": existing_test_diagnostics,
            "message": message,
        }

    except ai_client.AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    except UnitTestGenerationError as error:
        if existing_test_diagnostics and not error.existing_test_diagnostics:
            error.existing_test_diagnostics = existing_test_diagnostics
        safe_log_error("Unit test generation failed", error)
        raise HTTPException(
            status_code=error.status_code,
            detail=error.to_detail(),
        )

    except HTTPException:
        raise

    except Exception as error:

        safe_log_error("Unit test generation failed", error)

        raise HTTPException(
            status_code=500,
            detail=safe_error_detail("Unit test generation failed", error)
        )


# ==========================================
# 9. PYTEST RESULT PARSER
# ==========================================

def parse_junit_report(
    report_path: Path
) -> dict:

    result = {
        "total_tests": 0,
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0
    }

    if not report_path.exists():
        return result

    try:
        root = ET.parse(report_path).getroot()

        suites = (
            [root]
            if root.tag == "testsuite"
            else root.findall(".//testsuite")
        )

        for suite in suites:

            result["total_tests"] += int(
                suite.attrib.get("tests", 0)
            )

            result["failed"] += int(
                suite.attrib.get("failures", 0)
            )

            result["errors"] += int(
                suite.attrib.get("errors", 0)
            )

            result["skipped"] += int(
                suite.attrib.get("skipped", 0)
            )

        result["passed"] = max(
            0,
            result["total_tests"]
            - result["failed"]
            - result["errors"]
            - result["skipped"]
        )

    except (ET.ParseError, ValueError):
        pass

    return result


def parse_actionable_test_findings(report_path: Path, project_id: str) -> list[dict]:
    """Return unconfirmed findings only for failures with concrete output."""
    if not report_path.is_file():
        return []
    try:
        root = ET.parse(report_path).getroot()
    except (ET.ParseError, OSError):
        return []

    suites = [root] if root.tag == "testsuite" else root.findall(".//testsuite")
    findings = []
    for suite in suites:
        for testcase in suite.findall("testcase"):
            for failure in (*testcase.findall("failure"), *testcase.findall("error")):
                message = failure.attrib.get("message", "").strip()
                detail = (failure.text or "").strip()
                evidence = "\n".join(part for part in (message, detail) if part)
                if not evidence:
                    continue
                class_name = testcase.attrib.get("classname", "").strip()
                test_name = testcase.attrib.get("name", "Failed test").strip()
                findings.append({
                    "project_id": project_id,
                    "source": "Unit Testing",
                    "severity": "informational",
                    "title": f"Test failure: {test_name}",
                    "description": evidence,
                    "location": "::".join(part for part in (class_name, test_name) if part),
                    "evidence": evidence,
                    "recommendation": "Inspect the failing assertion and related code before treating this as a source defect.",
                    "status": "unconfirmed",
                })
    return deduplicate_findings(findings)


# ==========================================
# 10. RUN UNIT TESTS ENDPOINT
# ==========================================

@router.post("/run-unit-tests/{project_id}")
async def run_unit_tests(
    project_id: str
):

    project_id = normalize_project_id(project_id)
    project_dir = get_project_directory(
        project_id
    )

    tests_directory = resolve_project_path(
        project_dir,
        "tests",
        must_exist=False,
    )
    test_files = [
        path
        for path in enumerate_project_files(project_dir, suffixes={".py"})
        if path.is_relative_to(tests_directory)
        and path.name.startswith("test_")
    ]

    if not tests_directory.is_dir() or not test_files:
        raise HTTPException(
            status_code=400,
            detail=(
                "No unit tests found. "
                "Generate unit tests first."
            )
        )

    report_path = resolve_project_path(
        project_dir,
        "unit_test_report.xml",
        must_exist=False,
    )

    if report_path.exists():
        report_path.unlink()

    command = [
        sys.executable,
        "-m",
        "pytest",
        *[str(path) for path in test_files],
        "-v",
        "--tb=short",
        "-p",
        "no:cacheprovider",
        f"--junitxml={report_path}"
    ]
    docker_inner_command = [
        "python",
        "-m",
        "pytest",
        *[f"/workspace/{path.relative_to(project_dir).as_posix()}" for path in test_files],
        "-v",
        "--tb=short",
        "-p",
        "no:cacheprovider",
        "--junitxml=/workspace/unit_test_report.xml",
    ]

    try:
        plan = build_execution_plan(
            project_dir,
            command,
            docker_inner_command=docker_inner_command,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error))

    try:

        process = await asyncio.to_thread(
            subprocess.run,
            plan["command"],
            cwd=plan["cwd"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PYTEST_TIMEOUT,
            shell=False,
            env=plan["env"],
        )

        test_results = parse_junit_report(
            report_path
        )
        findings = parse_actionable_test_findings(report_path, project_id)

        if process.returncode == 0:

            status = "passed"

            message = (
                "All unit tests passed successfully."
            )

        elif process.returncode == 1:

            status = "failed"

            message = (
                "Some unit tests failed. "
                "Check the test output."
            )

        else:

            status = "error"

            message = (
                "Pytest encountered an execution or "
                "collection error."
            )

        # A pytest infrastructure/collection error is not an actionable
        # test failure and must not be represented as a finding.
        if status != "failed":
            findings = []

        return {
            "status": status,
            "project_id": project_id,
            "project_name": project_dir.name,
            "framework": "pytest",
            **test_results,
            "findings": findings,
            "return_code": process.returncode,
            "stdout": process.stdout,
            "stderr": process.stderr,
            "timed_out": False,
            "isolation_mode": plan["isolation_mode"],
            "sandboxed": plan["sandboxed"],
            "isolation_warning": plan["isolation_warning"],
            "message": message
        }

    except subprocess.TimeoutExpired as error:

        stdout = error.stdout or ""
        stderr = error.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode(
                "utf-8",
                errors="replace"
            )

        if isinstance(stderr, bytes):
            stderr = stderr.decode(
                "utf-8",
                errors="replace"
            )

        return {
            "status": "timeout",
            "project_id": project_id,
            "project_name": project_dir.name,
            "framework": "pytest",
            "findings": [],
            "total_tests": 0,
            "passed": 0,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "return_code": None,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": True,
            "isolation_mode": plan["isolation_mode"],
            "sandboxed": plan["sandboxed"],
            "isolation_warning": plan["isolation_warning"],
            "message": (
                f"Unit tests exceeded the "
                f"{PYTEST_TIMEOUT}-second time limit."
            )
        }

    except Exception as error:

        safe_log_error("Unit test execution failed", error)

        raise HTTPException(
            status_code=500,
            detail=safe_error_detail("Unit test execution failed", error)
        )
