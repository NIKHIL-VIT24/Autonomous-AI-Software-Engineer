import ast
import asyncio
import functools
import json
import re
import sys
import sysconfig
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .code_optimizer import GENERATED_PROJECTS_DIR
from .findings import deduplicate_findings
from .security_utils import safe_error_detail
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
)


router = APIRouter(tags=["AI Dependency Analyzer"])

PYPI_URL = "https://pypi.org/pypi/{}/json"
NPM_URL = "https://registry.npmjs.org/{}/latest"
OSV_URL = "https://api.osv.dev/v1/query"

MAX_DEPENDENCIES = 40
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


def _extract_exact_version(specifier: str) -> str | None:
    match = re.search(r"(?:^|,|\s)==\s*([A-Za-z0-9.!+_-]+)", specifier)
    if match:
        return match.group(1)
    # npm exact semver version (e.g. "4.18.2")
    stripped = specifier.strip()
    if re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?", stripped):
        return stripped
    return None


def parse_requirements(project_dir: Path) -> list[dict]:
    requirements_file = resolve_project_path(project_dir, "requirements.txt", must_exist=False)
    dependencies = []
    if not requirements_file.is_file():
        return dependencies

    for line in requirements_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith(("-r ", "--requirement", "-e ", "--")):
            continue
        line = line.split(" #", 1)[0].strip()
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[.*?\])?\s*(.*)$", line)
        if not match:
            continue
        name, specifier = match.group(1), match.group(2).strip()
        if "@" in specifier:
            continue
        dependencies.append({
            "name": name,
            "declared_version": specifier or "Not pinned",
            "exact_version": _extract_exact_version(specifier),
            "source": "requirements.txt",
            "ecosystem": "PyPI",
        })
    return dependencies[:MAX_DEPENDENCIES]


def parse_pyproject_toml(project_dir: Path) -> list[dict]:
    """Parse Python dependencies from pyproject.toml (PEP 621 & Poetry)."""
    pyproject_file = resolve_project_path(project_dir, "pyproject.toml", must_exist=False)
    if not pyproject_file.is_file():
        return []
    try:
        data = tomllib.loads(pyproject_file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    if not isinstance(data, dict):
        return []

    deps: list[dict] = []

    def add_req_string(raw: str, source: str) -> None:
        if not isinstance(raw, str):
            return
        spec = raw.split(";", 1)[0].strip()
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[.*?\])?\s*(.*)$", spec)
        if not match:
            return
        name, specifier = match.group(1), match.group(2).strip()
        deps.append({
            "name": name,
            "declared_version": specifier or "Not pinned",
            "exact_version": _extract_exact_version(specifier),
            "source": source,
            "ecosystem": "PyPI",
        })

    project = data.get("project")
    if isinstance(project, dict):
        for raw in project.get("dependencies", []) or []:
            add_req_string(raw, "pyproject.toml")
        optional = project.get("optional-dependencies")
        if isinstance(optional, dict):
            for group, entries in optional.items():
                if isinstance(entries, list):
                    for raw in entries:
                        add_req_string(raw, f"pyproject.toml[{group}]")

    poetry = (data.get("tool") or {}).get("poetry") if isinstance(data.get("tool"), dict) else None
    if isinstance(poetry, dict) and isinstance(poetry.get("dependencies"), dict):
        for name, val in poetry["dependencies"].items():
            if name.lower() == "python":
                continue
            specifier = val if isinstance(val, str) else (val.get("version", "") if isinstance(val, dict) else "")
            deps.append({
                "name": name,
                "declared_version": specifier or "Not pinned",
                "exact_version": _extract_exact_version(specifier),
                "source": "pyproject.toml[poetry]",
                "ecosystem": "PyPI",
            })

    return deps[:MAX_DEPENDENCIES]


def parse_package_json(project_dir: Path) -> list[dict]:
    """Parse JavaScript/TypeScript dependencies from package.json."""
    pkg_file = resolve_project_path(project_dir, "package.json", must_exist=False)
    if not pkg_file.is_file():
        return []
    try:
        data = json.loads(pkg_file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []

    deps: list[dict] = []
    for group in ("dependencies", "devDependencies", "peerDependencies"):
        entries = data.get(group)
        if not isinstance(entries, dict):
            continue
        for name, specifier in entries.items():
            if not isinstance(name, str) or not isinstance(specifier, str):
                continue
            deps.append({
                "name": name,
                "declared_version": specifier or "Not pinned",
                "exact_version": _extract_exact_version(specifier),
                "source": f"package.json:{group}",
                "ecosystem": "npm",
            })
    return deps[:MAX_DEPENDENCIES]


@functools.lru_cache(maxsize=1)
def get_standard_library_modules() -> frozenset[str]:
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
    return frozenset(modules)


def scan_python_imports(project_dir: Path):
    imported = set()
    ignored = {".venv", "venv", "__pycache__", "node_modules", ".git", "tests"}
    standard_library = get_standard_library_modules()
    python_files = enumerate_project_files(project_dir, suffixes={".py"})

    for file_path in python_files:
        if any(part in ignored for part in file_path.parts):
            continue
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])

    local_modules = {file.stem for file in python_files if not any(part in ignored for part in file.parts)}
    return sorted(imported - standard_library - local_modules)


_ALLOWED_REGISTRY_HOSTS = frozenset({"pypi.org", "registry.npmjs.org", "api.osv.dev"})


def fetch_json(url: str, payload=None):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_REGISTRY_HOSTS:
        raise ValueError("Disallowed dependency registry URL.")
    headers = {"User-Agent": "DevPilot-AI-Dependency-Analyzer/1.0", "Accept": "application/json"}
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def check_pypi(package_name: str):
    try:
        data = fetch_json(PYPI_URL.format(urllib.parse.quote(package_name, safe="")))
        info = data.get("info", {})
        return {"latest_version": info.get("version"), "package_url": info.get("project_url"), "status": "checked"}
    except urllib.error.HTTPError as error:
        return {"latest_version": None, "status": "package_not_found" if error.code == 404 else "registry_error"}
    except Exception:
        return {"latest_version": None, "status": "registry_unavailable"}


def check_npm(package_name: str):
    try:
        data = fetch_json(NPM_URL.format(urllib.parse.quote(package_name, safe="")))
        return {"latest_version": data.get("version"), "package_url": f"https://www.npmjs.com/package/{package_name}", "status": "checked"}
    except urllib.error.HTTPError as error:
        return {"latest_version": None, "status": "package_not_found" if error.code == 404 else "registry_error"}
    except Exception:
        return {"latest_version": None, "status": "registry_unavailable"}


def _extract_osv_severity(vuln: dict) -> str:
    db_specific = vuln.get("database_specific")
    if isinstance(db_specific, dict):
        sev = str(db_specific.get("severity") or "").strip().lower()
        if sev in {"critical", "high", "medium", "low"}:
            return sev
        if sev == "moderate":
            return "medium"
    return "informational"


def check_osv(package_name: str, version: str, ecosystem: str = "PyPI"):
    try:
        result = fetch_json(
            OSV_URL,
            {"package": {"name": package_name, "ecosystem": ecosystem}, "version": version},
        )
        vulnerabilities = result.get("vulns", [])
        return {
            "status": "checked",
            "vulnerability_count": len(vulnerabilities),
            "vulnerabilities": [
                {
                    "id": item.get("id"),
                    "summary": item.get("summary", "No summary available"),
                    "modified": item.get("modified"),
                    "severity": _extract_osv_severity(item),
                }
                for item in vulnerabilities[:20]
            ],
        }
    except Exception:
        return {"status": "check_unavailable", "vulnerability_count": None, "vulnerabilities": []}


def analyze_dependencies(project_dir: Path):
    py_reqs = parse_requirements(project_dir)
    py_toml = parse_pyproject_toml(project_dir)
    js_deps = parse_package_json(project_dir)

    seen_py = set()
    python_deps = []
    for dep in (*py_reqs, *py_toml):
        key = dep["name"].lower().replace("-", "_").replace(".", "_")
        if key not in seen_py:
            seen_py.add(key)
            python_deps.append(dep)

    dependencies = [*python_deps, *js_deps][:MAX_DEPENDENCIES]
    imported_modules = scan_python_imports(project_dir)
    undeclared = []
    for module in imported_modules:
        package_name = IMPORT_TO_PACKAGE.get(module, module)
        normalized = package_name.lower().replace("-", "_").replace(".", "_")
        if normalized not in seen_py:
            undeclared.append({"name": package_name, "import_name": module, "status": "not_declared"})

    for dependency in dependencies:
        package_name = dependency["name"]
        ecosystem = dependency.get("ecosystem", "PyPI")
        registry = check_npm(package_name) if ecosystem == "npm" else check_pypi(package_name)
        dependency["latest_version"] = registry["latest_version"]
        dependency["registry_status"] = registry["status"]

        exact_version = dependency["exact_version"]
        if exact_version:
            dependency["version_to_check"] = exact_version
            dependency["outdated"] = bool(
                registry.get("latest_version") and registry["latest_version"] != exact_version
            )
            dependency["vulnerability_check"] = check_osv(package_name, exact_version, ecosystem=ecosystem)
        else:
            dependency["version_to_check"] = None
            dependency["outdated"] = None
            dependency["vulnerability_check"] = {
                "status": "skipped",
                "vulnerability_count": None,
                "vulnerabilities": [],
                "reason": "An exact package version is not pinned.",
            }
        dependency.pop("exact_version", None)

    return dependencies, undeclared


@router.post("/analyze-dependencies")
async def analyze_project_dependencies(request: DependencyAnalysisRequest):
    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(project_id)

    requirements_file = project_dir / "requirements.txt"
    pyproject_file = project_dir / "pyproject.toml"
    package_json_file = project_dir / "package.json"
    manifests_found = [
        name
        for name, path in (
            ("requirements.txt", requirements_file),
            ("pyproject.toml", pyproject_file),
            ("package.json", package_json_file),
        )
        if path.is_file()
    ]

    try:
        declared, undeclared = await asyncio.to_thread(analyze_dependencies, project_dir)
    except Exception as error:
        raise HTTPException(status_code=500, detail=safe_error_detail("Dependency analysis failed", error))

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
                f"The import {item.get('import_name')!r} maps to package {package_name!r}, "
                "which is not listed in the project's declared dependencies."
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
            severity = vulnerability.get("severity") or "informational"
            latest = dependency.get("latest_version")
            rec = (
                f"Review advisory {identifier} and evaluate upgrading {package_name} to a patched version"
                + (f" (latest observed: {latest})." if latest else ".")
            )
            findings_to_normalize.append({
                "project_id": project_id,
                "source": "Dependency Analyzer",
                "severity": severity,
                "title": f"Known vulnerability in {package_name} ({identifier})",
                "description": summary,
                "package_name": package_name,
                "evidence": {"id": identifier, "summary": summary, "ecosystem": dependency.get("ecosystem", "PyPI")},
                "recommendation": rec,
                "status": "confirmed",
            })

    canonical_findings = deduplicate_findings(findings_to_normalize)

    return {
        "status": "completed",
        "project_id": project_id,
        "requirements_found": requirements_file.is_file(),
        "manifests_found": manifests_found,
        "total_declared": len(declared),
        "total_imports_not_declared": len(undeclared),
        "declared_dependencies": declared,
        "undeclared_imports": undeclared,
        "findings": canonical_findings,
        "message": (
            "Dependency analysis completed across supported manifests (requirements.txt, pyproject.toml, package.json). "
            "No dependencies were automatically modified."
        ),
    }
