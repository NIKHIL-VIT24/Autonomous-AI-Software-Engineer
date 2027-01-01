import ast
import asyncio
import hashlib
import json
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from google.genai import types
from . import ai_client
from .auto_repair import run_project_tests
from .security_utils import safe_error_detail, safe_log_error
from .project_store import (
    ensure_safe_directory,
    enumerate_project_files,
    is_sensitive_project_path,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
    resolve_storage_path,
)


# ==========================================
# 1. CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent
GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"
OPT_PREVIEWS_DIR = BASE_DIR / "optimization_previews"
OPT_BACKUPS_DIR = BASE_DIR / "optimization_backups"

OPT_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
MAX_TOTAL_SOURCE_BYTES = 160_000
MAX_FILE_BYTES = 60_000
MAX_OPTIMIZED_FILES = 10

ALLOWED_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css"}
IGNORED_DIRS = {
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".git",
    "tests",
    "optimization_backups",
}

router = APIRouter()

# Legacy in-memory pointer kept synchronized with disk-persisted previews.
pending_optimizations: dict[str, dict] = {}


# ==========================================
# 2. REQUEST MODELS
# ==========================================

class OptimizationRequest(BaseModel):
    project_id: str = Field(..., min_length=8, max_length=8)


class ApplyOptimizationRequest(BaseModel):
    project_id: str = Field(..., min_length=8, max_length=8)
    approved: bool
    opt_id: str | None = Field(default=None, min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$")


class RollbackOptimizationRequest(BaseModel):
    project_id: str = Field(..., min_length=8, max_length=8, pattern=r"^[a-fA-F0-9]{8}$")
    opt_id: str = Field(..., min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$")


# ==========================================
# 3. STORAGE & SAFETY HELPERS
# ==========================================

def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write_bytes(target: Path, content: bytes, suffix: str) -> None:
    if target.is_symlink():
        raise OSError("Target path is a symbolic link.")
    temp = target.with_name(f"{target.name}{suffix}")
    if temp.exists() or temp.is_symlink():
        raise OSError("Temporary file already exists.")
    try:
        with temp.open("xb") as handle:
            handle.write(content)
        temp.replace(target)
    finally:
        if temp.exists():
            temp.unlink()


def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)


def _preview_file(opt_id: str) -> Path:
    if not OPT_ID_PATTERN.fullmatch(opt_id):
        raise HTTPException(status_code=400, detail="Invalid optimization ID.")
    root = ensure_safe_directory(OPT_PREVIEWS_DIR, create=True, allowed_root=BASE_DIR)
    return resolve_storage_path(root, f"{opt_id}.json", must_exist=False, allowed_root=BASE_DIR)


def _project_pointer_file(project_id: str) -> Path:
    root = ensure_safe_directory(OPT_PREVIEWS_DIR, create=True, allowed_root=BASE_DIR)
    return resolve_storage_path(root, f"latest_{normalize_project_id(project_id)}.txt", must_exist=False, allowed_root=BASE_DIR)


def _save_preview(project_id: str, opt_id: str, record: dict) -> None:
    _atomic_write_bytes(
        _preview_file(opt_id),
        json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"),
        ".tmp",
    )
    _atomic_write_bytes(_project_pointer_file(project_id), opt_id.encode("ascii"), ".tmp")
    pending_optimizations[project_id] = record


def _load_preview(project_id: str, opt_id: str | None = None) -> tuple[str | None, dict | None]:
    resolved_id = opt_id
    if resolved_id is None:
        pointer = _project_pointer_file(project_id)
        if pointer.is_file():
            resolved_id = pointer.read_text(encoding="ascii").strip()
    if resolved_id and OPT_ID_PATTERN.fullmatch(resolved_id):
        path = _preview_file(resolved_id)
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("project_id") == project_id:
                    return resolved_id, data
            except (OSError, json.JSONDecodeError):
                pass
    legacy = pending_optimizations.get(project_id)
    if legacy:
        return legacy.get("opt_id"), legacy
    return None, None


def _clear_preview(project_id: str, opt_id: str | None) -> None:
    pending_optimizations.pop(project_id, None)
    pointer = _project_pointer_file(project_id)
    if pointer.is_file():
        pointer.unlink()
    if opt_id and OPT_ID_PATTERN.fullmatch(opt_id):
        path = _preview_file(opt_id)
        if path.is_file():
            path.unlink()


def _backup_dir(project_id: str, opt_id: str, *, create: bool = False) -> Path:
    normalized = normalize_project_id(project_id)
    if not OPT_ID_PATTERN.fullmatch(opt_id):
        raise HTTPException(status_code=400, detail="Invalid optimization ID.")
    root = ensure_safe_directory(OPT_BACKUPS_DIR, create=create, allowed_root=BASE_DIR)
    project_root = resolve_storage_path(root, normalized, must_exist=False, allowed_root=BASE_DIR)
    if create:
        project_root.mkdir(parents=True, exist_ok=True)
    project_root = ensure_safe_directory(project_root, allowed_root=root)
    entry = resolve_storage_path(project_root, opt_id, must_exist=False, allowed_root=root)
    if create:
        entry.mkdir(exist_ok=False)
    return ensure_safe_directory(entry, allowed_root=root)


def _manifest_path(backup_dir: Path) -> Path:
    return resolve_storage_path(
        backup_dir.parent, f"{backup_dir.name}.manifest.json", must_exist=False, allowed_root=BASE_DIR
    )


# ==========================================
# 4. READ PROJECT SOURCE FILES (BOUNDED)
# ==========================================

def read_source_files(project_dir: Path) -> tuple[dict[str, str], bool]:
    """Read supported source files including subdirectories with explicit truncation flag."""
    source_files: dict[str, str] = {}
    total_bytes = 0
    truncated = False

    for file_path in enumerate_project_files(project_dir, suffixes=ALLOWED_EXTENSIONS):
        relative = file_path.relative_to(project_dir)
        if any(part.casefold() in IGNORED_DIRS for part in relative.parts):
            continue
        if file_path.name.endswith(".pre_optimization"):
            continue
        try:
            raw = file_path.read_bytes()
        except OSError:
            continue
        if len(raw) > MAX_FILE_BYTES:
            truncated = True
            continue
        if total_bytes + len(raw) > MAX_TOTAL_SOURCE_BYTES:
            truncated = True
            break
        source_files[relative.as_posix()] = raw.decode("utf-8", errors="replace")
        total_bytes += len(raw)

    if not source_files:
        raise HTTPException(status_code=400, detail="No supported source files found.")
    return source_files, truncated


# ==========================================
# 5. VALIDATE OPTIMIZED FILES (MULTI-FILE + NESTED PATHS)
# ==========================================

def validate_optimized_files(optimized_files: dict) -> dict[str, str]:
    if not isinstance(optimized_files, dict):
        raise ValueError("Invalid optimized files format.")
    if len(optimized_files) > MAX_OPTIMIZED_FILES:
        raise ValueError(f"At most {MAX_OPTIMIZED_FILES} files may be optimized at once.")

    validated: dict[str, str] = {}
    for file_name, content in optimized_files.items():
        if not isinstance(file_name, str) or not file_name:
            raise ValueError("Invalid file name.")
        normalized = file_name.replace("\\", "/")
        relative_path = Path(normalized)
        if (
            relative_path.is_absolute()
            or ".." in relative_path.parts
            or ":" in normalized
            or any(part.startswith(".") for part in relative_path.parts)
            or any(is_sensitive_project_path(Path(part)) for part in relative_path.parts)
            or any(part.casefold() in IGNORED_DIRS for part in relative_path.parts)
            or relative_path.name.startswith("test_")
            or relative_path.suffix.lower() not in ALLOWED_EXTENSIONS
        ):
            raise ValueError(f"Unsupported or unsafe file path: {file_name}")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"Empty optimized content: {file_name}")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError(f"Optimized file exceeds size limit: {file_name}")
        if relative_path.suffix.lower() == ".py":
            try:
                ast.parse(content)
            except SyntaxError as error:
                raise ValueError(f"Invalid Python syntax in {normalized}: {error}")
        validated[normalized] = content
    return validated


def filter_meaningful_changes(source_files: dict[str, str], optimized_files: dict[str, str]) -> dict[str, str]:
    meaningful = {}
    for file_name, new_content in optimized_files.items():
        original_content = source_files.get(file_name)
        if original_content is None:
            raise ValueError(f"AI returned an unknown file: {file_name}")
        original_norm = "\n".join(line.rstrip() for line in original_content.splitlines()).strip()
        new_norm = "\n".join(line.rstrip() for line in new_content.splitlines()).strip()
        if original_norm != new_norm:
            meaningful[file_name] = new_content
    return meaningful


def _compute_metrics(original: str, optimized: str) -> dict[str, int]:
    orig_bytes = len(original.encode("utf-8"))
    opt_bytes = len(optimized.encode("utf-8"))
    orig_lines = len(original.splitlines())
    opt_lines = len(optimized.splitlines())
    return {
        "original_bytes": orig_bytes,
        "optimized_bytes": opt_bytes,
        "byte_delta": opt_bytes - orig_bytes,
        "original_lines": orig_lines,
        "optimized_lines": opt_lines,
        "line_delta": opt_lines - orig_lines,
    }


# ==========================================
# 6. AI CODE OPTIMIZATION
# ==========================================

def optimize_project(source_files: dict[str, str]):
    prompt = f"""
You are a senior software performance engineer.

Analyze the following project source files.

SOURCE FILES:

{json.dumps(source_files, indent=2)}

YOUR TASKS:

1. Identify inefficient or repetitive code.
2. Improve readability and maintainability.
3. Improve performance where genuinely possible.
4. Preserve all existing functionality and public interfaces.
5. Do not remove features or introduce unnecessary dependencies.
6. Return only files that genuinely need optimization.
7. Do not make formatting-only or whitespace-only changes.
8. Do not modify test files.

Return valid JSON in this exact structure:

{{
    "analysis": "Explain the problems and measurable improvements.",
    "optimized_files": {{
        "relative/path.py": "Complete optimized source code"
    }}
}}
"""
    try:
        response = ai_client.generate_content(
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.2,
                response_mime_type="application/json",
            ),
        )
        if not response.text:
            raise ValueError("Gemini returned an empty response.")
        result = json.loads(response.text)
        analysis = result.get("analysis", "")
        optimized_files = result.get("optimized_files", {})
        if not isinstance(analysis, str) or not isinstance(optimized_files, dict):
            raise ValueError("Invalid optimization response format.")
        if optimized_files:
            optimized_files = validate_optimized_files(optimized_files)
            optimized_files = filter_meaningful_changes(source_files, optimized_files)
        return analysis, optimized_files
    except ai_client.AIConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except HTTPException:
        raise
    except Exception as error:
        safe_log_error("AI optimization failed", error)
        raise HTTPException(status_code=500, detail=safe_error_detail("AI optimization failed", error))


# ==========================================
# 7. ENDPOINTS (PREVIEW / APPLY / ROLLBACK)
# ==========================================

@router.post("/optimize-code")
async def generate_optimization(request: OptimizationRequest):
    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(project_id)
    source_files, truncated = read_source_files(project_dir)

    analysis, optimized_files = await asyncio.to_thread(optimize_project, source_files)
    if not optimized_files:
        old_id, _ = _load_preview(project_id)
        _clear_preview(project_id, old_id)
        return {
            "status": "no_changes",
            "project_id": project_id,
            "analysis": analysis,
            "files_changed": [],
            "preview": {},
            "source_truncated": truncated,
            "message": "No meaningful optimizations were identified.",
        }

    opt_id = uuid.uuid4().hex
    original_hashes = {}
    proposed_hashes = {}
    preview = {}
    for file_name, new_content in optimized_files.items():
        old_content = source_files[file_name]
        original_hashes[file_name] = _sha256(resolve_project_path(project_dir, file_name).read_bytes())
        proposed_hashes[file_name] = _sha256(new_content.encode("utf-8"))
        preview[file_name] = {
            "original_code": old_content,
            "optimized_code": new_content,
            "metrics": _compute_metrics(old_content, new_content),
        }

    record = {
        "opt_id": opt_id,
        "project_id": project_id,
        "project_dir": str(project_dir.resolve()),
        "files": optimized_files,
        "original_files": {k: source_files[k] for k in optimized_files},
        "original_hashes": original_hashes,
        "proposed_hashes": proposed_hashes,
    }
    _save_preview(project_id, opt_id, record)

    return {
        "status": "preview_ready",
        "opt_id": opt_id,
        "project_id": project_id,
        "analysis": analysis,
        "files_changed": list(optimized_files.keys()),
        "preview": preview,
        "source_truncated": truncated,
        "message": "Optimization preview generated and persisted. Review before applying.",
    }


@router.post("/apply-optimization")
async def apply_optimization(request: ApplyOptimizationRequest):
    project_id = normalize_project_id(request.project_id)
    opt_id, pending = _load_preview(project_id, request.opt_id)

    if not request.approved:
        _clear_preview(project_id, opt_id)
        return {
            "status": "cancelled",
            "message": "Optimization was not applied.",
        }

    if not pending:
        raise HTTPException(
            status_code=404,
            detail="No pending optimization found. Generate a new preview.",
        )

    project_dir = get_project_directory(project_id)
    if str(project_dir.resolve()) != pending.get("project_dir"):
        raise HTTPException(status_code=400, detail="Project directory changed. Generate a new preview.")

    # Verify original file hashes before modifying anything.
    validated_entries = []
    for file_name, new_content in pending["files"].items():
        target = resolve_project_path(project_dir, file_name)
        if not target.is_file():
            raise HTTPException(status_code=409, detail=f"{file_name} no longer exists. Generate a new preview.")
        current_bytes = target.read_bytes()
        expected_hash = (pending.get("original_hashes") or {}).get(file_name)
        if expected_hash is not None:
            if _sha256(current_bytes) != expected_hash:
                raise HTTPException(
                    status_code=409,
                    detail=f"{file_name} changed after preview generation. Generate a new preview.",
                )
        elif current_bytes.decode("utf-8", errors="replace") != pending["original_files"].get(file_name):
            raise HTTPException(
                status_code=409,
                detail=f"{file_name} changed after preview generation. Generate a new preview.",
            )
        new_bytes = new_content.encode("utf-8")
        validated_entries.append({
            "path": file_name,
            "target": target,
            "original_bytes": current_bytes,
            "new_bytes": new_bytes,
            "original_sha256": _sha256(current_bytes),
            "applied_sha256": _sha256(new_bytes),
        })

    resolved_opt_id = opt_id or uuid.uuid4().hex
    backup_dir = _backup_dir(project_id, resolved_opt_id, create=True)
    written: list[dict] = []
    try:
        for item in validated_entries:
            backup_file = resolve_storage_path(backup_dir, item["path"], must_exist=False, allowed_root=BASE_DIR)
            backup_file.parent.mkdir(parents=True, exist_ok=True)
            backup_file = resolve_storage_path(backup_dir, item["path"], must_exist=False, allowed_root=BASE_DIR)
            with backup_file.open("xb") as handle:
                handle.write(item["original_bytes"])

        manifest = {
            "project_id": project_id,
            "opt_id": resolved_opt_id,
            "files": [
                {
                    "path": item["path"],
                    "original_sha256": item["original_sha256"],
                    "applied_sha256": item["applied_sha256"],
                }
                for item in validated_entries
            ],
            "rolled_back": False,
        }
        _atomic_write_bytes(
            _manifest_path(backup_dir),
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            ".tmp",
        )

        for item in validated_entries:
            _atomic_write_bytes(item["target"], item["new_bytes"], ".devpilot-opt-tmp")
            written.append(item)

        _clear_preview(project_id, resolved_opt_id)
        verification = await asyncio.to_thread(run_project_tests, project_dir)
        manifest["verification"] = {
            key: verification[key]
            for key in ("status", "return_code", "timed_out", "message")
        }
        _atomic_write_bytes(
            _manifest_path(backup_dir),
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            ".tmp",
        )

        return {
            "status": "success",
            "opt_id": resolved_opt_id,
            "project_id": project_id,
            "files_modified": [item["path"] for item in validated_entries],
            "backup_location": str(backup_dir),
            "verification": verification,
            "message": "Approved optimizations applied successfully with backup and verification.",
        }
    except Exception as error:
        for item in reversed(written):
            try:
                if _sha256(item["target"].read_bytes()) == item["applied_sha256"]:
                    _atomic_write_bytes(item["target"], item["original_bytes"], ".devpilot-opt-rec-tmp")
            except OSError:
                pass
        if isinstance(error, HTTPException):
            raise
        safe_log_error("Apply optimization failed", error)
        raise HTTPException(status_code=500, detail=safe_error_detail("Could not apply optimization", error))


@router.post("/rollback-optimization")
async def rollback_optimization(request: RollbackOptimizationRequest):
    """Restore files from a verified optimization backup if no newer edits occurred."""
    project_id = normalize_project_id(request.project_id)
    try:
        backup_dir = _backup_dir(project_id, request.opt_id, create=False)
    except HTTPException as error:
        if error.status_code == 404:
            raise HTTPException(status_code=404, detail="Optimization backup not found.")
        raise

    manifest_file = _manifest_path(backup_dir)
    if not manifest_file.is_file():
        raise HTTPException(status_code=404, detail="Optimization backup metadata not found.")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if manifest.get("project_id") != project_id or manifest.get("opt_id") != request.opt_id:
        raise HTTPException(status_code=400, detail="Optimization backup metadata mismatch.")
    if manifest.get("rolled_back"):
        raise HTTPException(status_code=409, detail="This optimization was already rolled back.")

    project_dir = get_project_directory(project_id)
    restore_entries = []
    for item in manifest.get("files", []):
        target = resolve_project_path(project_dir, item["path"])
        if not target.is_file() or _sha256(target.read_bytes()) != item["applied_sha256"]:
            raise HTTPException(
                status_code=409,
                detail=f"{item['path']} changed after optimization; rollback refused.",
            )
        backup_file = resolve_storage_path(backup_dir, item["path"], must_exist=True, allowed_root=BASE_DIR)
        original_bytes = backup_file.read_bytes()
        if _sha256(original_bytes) != item["original_sha256"]:
            raise HTTPException(
                status_code=409,
                detail=f"Backup integrity check failed for {item['path']}.",
            )
        restore_entries.append((item["path"], target, original_bytes))

    for _path, target, original_bytes in restore_entries:
        _atomic_write_bytes(target, original_bytes, ".devpilot-opt-rb-tmp")

    manifest["rolled_back"] = True
    _atomic_write_bytes(
        manifest_file,
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        ".tmp",
    )

    return {
        "status": "success",
        "project_id": project_id,
        "opt_id": request.opt_id,
        "restored_files": [p for p, _, _ in restore_entries],
        "message": "Optimization changes were rolled back from the verified backup.",
    }
