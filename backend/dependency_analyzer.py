
import ast
import asyncio
import json
import re
import sys
import sysconfig
import urllib.request
import urllib.error
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .code_optimizer import GENERATED_PROJECTS_DIR
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
)
from .findings import deduplicate_findings


router = APIRouter(tags=["AI Dependency Analyzer"])

PYPI_URL = "https://pypi.org/pypi/{}/json"
OSV_URL = "https://api.osv.dev/v1/query"

MAX_DEPENDENCIES = 25
REQUEST_TIMEOUT = 10


class DependencyAnalysisRequest(BaseModel):
    project_id: str = Field(
        ...,
        min_length=8,
        max_length=8,
        pattern=r"^[a-fA-F0-9]{8}$"
    )


IMPORT_TO_PACKAGE = {
    "PIL": "Pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "Crypto": "pycryptodome",
    "serial": "pyserial",
    "jwt": "PyJWT",
    "requests": "requests",
}



def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(
        project_id,
        GENERATED_PROJECTS_DIR,
        preferred_project_name="dependency_test_project",
    )



def parse_requirements(project_dir: Path):

    requirements_file = resolve_project_path(
        project_dir,
        "requirements.txt",
        must_exist=False,
    )

    dependencies = []

    if not requirements_file.is_file():
        return dependencies

    lines = requirements_file.read_text(
        encoding="utf-8"
    ).splitlines()

    for line in lines:

        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith(("-r ", "--requirement", "-e ", "--")):
            continue

        line = line.split(" #", 1)[0].strip()

        match = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[.*?\])?\s*(.*)$",
            line
        )

        if not match:
            continue

        name = match.group(1)
        specifier = match.group(2).strip()

        # Skip direct URLs and unsupported references.
        if "@" in specifier:
            continue

        exact_version = None

        exact_match = re.search(
            r"(?:^|,)\s*==\s*([A-Za-z0-9.!+_-]+)",
            specifier
        )

        if exact_match:
            exact_version = exact_match.group(1)

        dependencies.append({
            "name": name,
            "declared_version": specifier or "Not pinned",
            "exact_version": exact_version,
            "source": "requirements.txt"
        })

    return dependencies[:MAX_DEPENDENCIES]


def get_standard_library_modules():

    modules = set(sys.builtin_module_names)

    stdlib_path = sysconfig.get_path("stdlib")

    if stdlib_path:

        directory = Path(stdlib_path)

        if directory.exists():

            for item in directory.iterdir():

                if item.is_dir() and item.name.isidentifier():
                    modules.add(item.name)

                elif item.is_file() and item.suffix == ".py":
                    modules.add(item.stem)

    return modules


def scan_python_imports(project_dir: Path):

    imported = set()

    ignored = {
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".git",
        "tests"
    }

    standard_library = get_standard_library_modules()

    python_files = enumerate_project_files(project_dir, suffixes={".py"})

    for file_path in python_files:

        if any(part in ignored for part in file_path.parts):
            continue

        try:
            content = file_path.read_text(encoding="utf-8")
            tree = ast.parse(content)

        except (OSError, UnicodeDecodeError, SyntaxError):
            continue

        for node in ast.walk(tree):

            if isinstance(node, ast.Import):

                for alias in node.names:
                    imported.add(alias.name.split(".")[0])

            elif isinstance(node, ast.ImportFrom):

                if node.module:
                    imported.add(node.module.split(".")[0])

    local_modules = {
        file.stem
        for file in python_files
        if not any(part in ignored for part in file.parts)
    }

    return sorted(imported - standard_library - local_modules)


def fetch_json(url: str, payload=None):

    headers = {
        "User-Agent": "DevPilot-AI-Dependency-Analyzer/1.0",
        "Accept": "application/json"
    }

    data = None
    method = "GET"

    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method
    )

    with urllib.request.urlopen(
        request,
        timeout=REQUEST_TIMEOUT
    ) as response:
        return json.loads(response.read().decode("utf-8"))


def check_pypi(package_name: str):

    try:
        data = fetch_json(
            PYPI_URL.format(package_name)
        )

        info = data.get("info", {})

        return {
            "latest_version": info.get("version"),
            "package_url": info.get("project_url"),
            "status": "checked"
        }

    except urllib.error.HTTPError as error:

        if error.code == 404:
            return {
                "latest_version": None,
                "status": "package_not_found"
            }

        return {
            "latest_version": None,
            "status": "registry_error"
        }

    except Exception:
        return {
            "latest_version": None,
            "status": "registry_unavailable"
        }


def check_osv(package_name: str, version: str):

    try:
        result = fetch_json(
            OSV_URL,
            {
                "package": {
                    "name": package_name,
                    "ecosystem": "PyPI"
                },
                "version": version
            }
        )

        vulnerabilities = result.get("vulns", [])

        return {
            "status": "checked",
            "vulnerability_count": len(vulnerabilities),
            "vulnerabilities": [
                {
                    "id": item.get("id"),
                    "summary": item.get("summary", "No summary available"),
                    "modified": item.get("modified")
                }
                for item in vulnerabilities[:20]
            ]
        }

    except Exception:
        return {
            "status": "check_unavailable",
            "vulnerability_count": None,
            "vulnerabilities": []
        }


def analyze_dependencies(project_dir: Path):

    dependencies = parse_requirements(project_dir)

    imported_modules = scan_python_imports(project_dir)

    declared_names = {
        item["name"].lower().replace("-", "_").replace(".", "_")
        for item in dependencies
    }

    undeclared = []

    for module in imported_modules:

        package_name = IMPORT_TO_PACKAGE.get(module, module)

        normalized = (
            package_name.lower()
            .replace("-", "_")
            .replace(".", "_")
        )

        if normalized not in declared_names:

            undeclared.append({
                "name": package_name,
                "import_name": module,
                "status": "not_declared"
            })

    for dependency in dependencies:

        package_name = dependency["name"]

        # Check latest published PyPI version.
        pypi = check_pypi(package_name)

        dependency["latest_version"] = pypi["latest_version"]
        dependency["registry_status"] = pypi["status"]

        exact_version = dependency["exact_version"]

        if exact_version:

            dependency["version_to_check"] = exact_version

            dependency["vulnerability_check"] = check_osv(
                package_name,
                exact_version
            )

        else:

            dependency["version_to_check"] = None

            dependency["vulnerability_check"] = {
                "status": "skipped",
                "vulnerability_count": None,
                "vulnerabilities": [],
                "reason": "An exact package version is not pinned."
            }

        dependency.pop("exact_version", None)

    return dependencies, undeclared


@router.post("/analyze-dependencies")
async def analyze_project_dependencies(
    request: DependencyAnalysisRequest
):

    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(project_id)

    requirements_file = project_dir / "requirements.txt"

    try:
        declared, undeclared = await asyncio.to_thread(analyze_dependencies, project_dir)

    except Exception as error:

        raise HTTPException(
            status_code=500,
            detail=f"Dependency analysis failed: {str(error)}"
        )

    findings_to_normalize = []
    for item in undeclared:
        package_name = item.get("name")
        if not package_name or item.get("status") != "not_declared":
            continue
        findings_to_normalize.append({
            "project_id": project_id,
            "source": "Dependency Analyzer",
            "severity": "informational",
            "title": f"Undeclared imported package: {package_name}",
            "description": (
                f"The import {item.get('import_name')!r} maps to package "
                f"{package_name!r}, which is not listed in the project's "
                "declared dependencies."
            ),
            "package_name": package_name,
            "evidence": {"import_name": item.get("import_name"), "status": item["status"]},
            "recommendation": "Confirm this is an external runtime dependency and declare it if needed.",
            "status": "confirmed",
        })

    for dependency in declared:
        check = dependency.get("vulnerability_check") or {}
        if check.get("status") != "checked":
            continue
        for vulnerability in check.get("vulnerabilities", []):
            identifier = vulnerability.get("id")
            summary = vulnerability.get("summary")
            if not identifier or not summary:
                continue
            package_name = dependency.get("name")
            findings_to_normalize.append({
                "project_id": project_id,
                "source": "Dependency Analyzer",
                # The OSV response excerpt has no severity field, so use the
                # neutral informational classification rather than infer one.
                "severity": "informational",
                "title": f"Known vulnerability in {package_name}",
                "description": summary,
                "package_name": package_name,
                "evidence": {"id": identifier, "summary": summary},
                "recommendation": "Review the referenced advisory and update to a version that addresses it.",
                "status": "confirmed",
            })
    canonical_findings = deduplicate_findings(findings_to_normalize)

    return {
        "status": "completed",
        "project_id": project_id,
        "requirements_found": requirements_file.is_file(),
        "total_declared": len(declared),
        "total_imports_not_declared": len(undeclared),
        "declared_dependencies": declared,
        "undeclared_imports": undeclared,
        "findings": canonical_findings,
        "message": (
            "Dependency analysis completed. "
            "External package checks may be unavailable if the backend "
            "cannot reach PyPI or OSV."
        )
    }
