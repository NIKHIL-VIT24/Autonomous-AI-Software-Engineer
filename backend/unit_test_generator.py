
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
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
    safe_subprocess_env,
)
from .findings import deduplicate_findings
from .sandbox import build_execution_plan
from .security_utils import safe_error_detail, safe_log_error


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


def read_project_source(project_dir: Path) -> str:

    source_files = []

    ignored_directories = {
        "__pycache__",
        ".venv",
        "venv",
        "env",
        ".git",
        ".pytest_cache",
        "node_modules"
    }

    for file_path in enumerate_project_files(project_dir, suffixes={".py"}):
        if any(
            part in ignored_directories
            for part in file_path.relative_to(project_dir).parts
        ):
            continue

        if file_path.name.startswith("test_"):
            continue

        try:
            relative_path = file_path.relative_to(
                project_dir
            )

            content = file_path.read_text(
                encoding="utf-8"
            )

            source_files.append(
                f"--- FILE: {relative_path} ---\n{content}"
            )

        except (OSError, UnicodeDecodeError):
            continue

    if not source_files:
        raise ValueError(
            "No Python source files found in this project."
        )

    return "\n\n".join(source_files)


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

        if not filename.startswith("tests/"):
            raise ValueError(
                f"Test file must be inside tests/: {filename}"
            )

        if not filename.endswith(".py"):
            raise ValueError(
                f"Test file must be a Python file: {filename}"
            )

        if ".." in Path(filename).parts:
            raise ValueError(
                "Invalid test file path."
            )

        if not Path(filename).name.startswith("test_"):
            raise ValueError(
                f"Test filename must start with test_: {filename}"
            )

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
) -> str:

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

    return source_code


def generate_calculator_fallback(
    source_code: str
) -> tuple:

    calculator_source = extract_file_source(
        source_code,
        "calculator.py"
    )

    tree = ast.parse(calculator_source)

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

    except Exception as error:

        print(
            "AI test generation failed. "
            "Trying automatic fallback:",
            str(error),
            flush=True
        )

        try:
            return generate_calculator_fallback(
                source_code
            )

        except Exception as fallback_error:

            raise ValueError(
                "AI generation and automatic fallback failed. "
                f"AI error: {error}. "
                f"Fallback error: {fallback_error}"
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

    try:
        source_code = read_project_source(
            project_dir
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

        return {
            "status": "success",
            "project_id": project_id,
            "project_name": project_dir.name,
            "framework": generated.get(
                "framework",
                "pytest"
            ),
            "summary": generated.get(
                "summary",
                "Unit tests generated successfully."
            ),
            "total_files": len(saved_files),
            "test_files": saved_files,
            "message": "Unit tests generated successfully."
        }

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
