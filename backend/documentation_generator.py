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
from .security_utils import safe_error_detail, safe_log_error
from .project_store import (
    ensure_safe_directory,
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
    resolve_storage_path,
)


# ==========================================
# CONFIGURATION
# ==========================================

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent
GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"
DOC_PREVIEWS_DIR = BASE_DIR / "documentation_previews"
DOC_BACKUPS_DIR = BASE_DIR / "documentation_backups"
DOC_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
MAX_DOC_BYTES = 200_000


# ==========================================
# REQUEST MODELS
# ==========================================

class DocumentationRequest(BaseModel):
    project_id: str = Field(
        ...,
        description="Eight-character generated project ID"
    )


class ApplyDocumentationRequest(BaseModel):
    doc_id: str = Field(min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$")
    approved: bool = False


class RollbackDocumentationRequest(BaseModel):
    project_id: str = Field(min_length=8, max_length=8, pattern=r"^[a-fA-F0-9]{8}$")
    doc_id: str = Field(min_length=32, max_length=32, pattern=r"^[a-f0-9]{32}$")


# ==========================================
# HELPERS
# ==========================================

def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write_bytes(target: Path, content: bytes, suffix: str) -> None:
    if target.is_symlink():
        raise OSError("Target path is a symbolic link.")
    temp_path = target.with_name(f"{target.name}{suffix}")
    if temp_path.exists() or temp_path.is_symlink():
        raise OSError("Temporary file already exists.")
    try:
        with temp_path.open("xb") as handle:
            handle.write(content)
        temp_path.replace(target)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def _preview_path(doc_id: str) -> Path:
    if not DOC_ID_PATTERN.fullmatch(doc_id):
        raise HTTPException(status_code=400, detail="Invalid documentation preview ID.")
    preview_root = ensure_safe_directory(DOC_PREVIEWS_DIR, create=True, allowed_root=BASE_DIR)
    return resolve_storage_path(
        preview_root,
        f"{doc_id}.json",
        must_exist=False,
        allowed_root=BASE_DIR,
    )


def _save_preview(doc_id: str, payload: dict) -> None:
    target = _preview_path(doc_id)
    _atomic_write_bytes(
        target,
        json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
        ".tmp",
    )


def _load_preview(doc_id: str) -> dict:
    target = _preview_path(doc_id)
    if not target.is_file():
        raise HTTPException(
            status_code=404,
            detail="Documentation preview not found. Generate a new preview.",
        )
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=500, detail="Could not read documentation preview.")
    if not isinstance(data, dict):
        raise HTTPException(status_code=500, detail="Documentation preview is invalid.")
    return data


def _backup_dir(project_id: str, doc_id: str, *, create: bool = False) -> Path:
    normalized = normalize_project_id(project_id)
    if not DOC_ID_PATTERN.fullmatch(doc_id):
        raise HTTPException(status_code=400, detail="Invalid documentation preview ID.")
    root = ensure_safe_directory(DOC_BACKUPS_DIR, create=create, allowed_root=BASE_DIR)
    project_backup_dir = resolve_storage_path(
        root,
        normalized,
        must_exist=False,
        allowed_root=BASE_DIR,
    )
    if create:
        project_backup_dir.mkdir(parents=True, exist_ok=True)
    project_backup_dir = ensure_safe_directory(project_backup_dir, allowed_root=root)
    entry_dir = resolve_storage_path(
        project_backup_dir,
        doc_id,
        must_exist=False,
        allowed_root=root,
    )
    if create:
        entry_dir.mkdir(exist_ok=False)
    return ensure_safe_directory(entry_dir, allowed_root=root)


def _manifest_path(backup_dir: Path) -> Path:
    return resolve_storage_path(
        backup_dir.parent,
        f"{backup_dir.name}.manifest.json",
        must_exist=False,
        allowed_root=BASE_DIR,
    )


def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)


# ==========================================
# READ PROJECT FILES
# ==========================================

def read_project_files(project_dir: Path):

    project_files = {}

    supported_extensions = {
        ".py", ".js", ".jsx", ".ts", ".tsx",
        ".html", ".css", ".json", ".txt",
    }
    for file_path in enumerate_project_files(
        project_dir,
        suffixes=supported_extensions,
    ):
        if any(
            part in {
                ".venv", "venv", "__pycache__",
                "node_modules", ".git"
            }
            for part in file_path.relative_to(project_dir).parts
        ):
            continue

        if file_path.name == "README.md":
            continue

        try:
            relative_path = file_path.relative_to(project_dir)
            content = file_path.read_text(
                encoding="utf-8",
                errors="replace"
            )

            project_files[str(relative_path)] = content[:15000]

        except OSError:
            continue

    if not project_files:
        raise HTTPException(
            status_code=400,
            detail="No supported source files found."
        )

    return project_files


# ==========================================
# GENERATE DOCUMENTATION
# ==========================================

def generate_documentation(project_name, project_files):

    prompt = f"""
You are a professional technical documentation engineer.

Create a complete, professional README.md for this software project.

PROJECT NAME:
{project_name}

PROJECT SOURCE FILES:
{json.dumps(project_files, indent=2)}

Include these sections:

1. Project Title
2. Project Overview
3. Key Features
4. Technologies Used
5. Project Structure
6. Installation Requirements
7. Installation Steps
8. How to Run the Project
9. Usage Instructions
10. Example Usage, if applicable
11. Error Handling, if applicable
12. Future Improvements

IMPORTANT:
- Understand the actual source code before documenting.
- Do not invent features or dependencies.
- Give accurate commands based on the project.
- Use clear and professional English.
- Return only the README.md Markdown content.
"""

    try:
        response = ai_client.generate_content(
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.3
            )
        )

        documentation = response.text

        if not documentation or not documentation.strip():
            raise ValueError("Gemini returned empty documentation.")

        documentation = documentation.strip()

        documentation = re.sub(
            r"^```(?:markdown|md)?\s*",
            "",
            documentation,
            flags=re.IGNORECASE
        )

        documentation = re.sub(
            r"\s*```$",
            "",
            documentation
        )

        cleaned = documentation.strip()
        if len(cleaned.encode("utf-8")) > MAX_DOC_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Generated documentation exceeds the allowed size.",
            )
        return cleaned

    except ai_client.AIConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error))

    except HTTPException:
        raise

    except Exception as error:
        safe_log_error("Documentation generation failed", error)
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail("Documentation generation failed", error)
        )


# ==========================================
# PREVIEW-FIRST ENDPOINTS (P2 SAFE WORKFLOW)
# ==========================================

@router.post("/generate-documentation-preview")
async def generate_documentation_preview(request: DocumentationRequest):
    """Generate a README.md preview and persist it without modifying project files."""
    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(project_id)
    project_name = project_dir.name
    project_files = read_project_files(project_dir)

    documentation = await asyncio.to_thread(
        generate_documentation,
        project_name,
        project_files,
    )

    readme_path = resolve_project_path(project_dir, "README.md", must_exist=False)
    existing_found = readme_path.is_file()
    if existing_found:
        original_bytes = readme_path.read_bytes()
        original_content = original_bytes.decode("utf-8", errors="replace")
        original_sha256 = _sha256(original_bytes)
    else:
        original_content = None
        original_sha256 = None

    doc_id = uuid.uuid4().hex
    proposed_sha256 = _sha256(documentation.encode("utf-8"))
    _save_preview(
        doc_id,
        {
            "doc_id": doc_id,
            "project_id": project_id,
            "project_name": project_name,
            "project_dir": str(project_dir),
            "file_name": "README.md",
            "existing_readme_found": existing_found,
            "original_sha256": original_sha256,
            "proposed_sha256": proposed_sha256,
            "documentation": documentation,
        },
    )

    return {
        "status": "preview_ready",
        "doc_id": doc_id,
        "project_id": project_id,
        "project_name": project_name,
        "file_name": "README.md",
        "existing_readme_found": existing_found,
        "original_content": original_content,
        "documentation": documentation,
        "files_modified": False,
        "message": "Documentation preview ready. Review and approve before saving README.md.",
    }


@router.post("/apply-documentation")
async def apply_documentation(request: ApplyDocumentationRequest):
    """Apply or cancel a previously generated documentation preview with backup support."""
    preview_file = _preview_path(request.doc_id)
    if not request.approved:
        if preview_file.is_file():
            preview_file.unlink()
            return {
                "status": "cancelled",
                "doc_id": request.doc_id,
                "files_modified": False,
                "message": "Documentation preview was discarded. No files were changed.",
            }
        raise HTTPException(
            status_code=404,
            detail="Documentation preview was not found or was already discarded.",
        )

    proposal = _load_preview(request.doc_id)
    project_id = normalize_project_id(str(proposal.get("project_id", "")))
    project_dir = get_project_directory(project_id)
    if str(project_dir) != proposal.get("project_dir"):
        raise HTTPException(status_code=409, detail="Project directory changed. Generate a new preview.")

    documentation = proposal.get("documentation")
    if not isinstance(documentation, str) or not documentation.strip():
        raise HTTPException(status_code=422, detail="Documentation preview content is invalid.")
    new_bytes = documentation.encode("utf-8")
    if len(new_bytes) > MAX_DOC_BYTES:
        raise HTTPException(status_code=413, detail="Generated documentation exceeds the allowed size.")
    if _sha256(new_bytes) != proposal.get("proposed_sha256"):
        raise HTTPException(status_code=409, detail="Documentation preview failed its integrity check.")

    readme_path = resolve_project_path(project_dir, "README.md", must_exist=False)
    existing_found = bool(proposal.get("existing_readme_found"))
    original_sha256 = proposal.get("original_sha256")
    if existing_found:
        if not readme_path.is_file():
            raise HTTPException(status_code=409, detail="README.md changed after preview generation.")
        current_bytes = readme_path.read_bytes()
        if _sha256(current_bytes) != original_sha256:
            raise HTTPException(
                status_code=409,
                detail="README.md changed after preview generation. Generate a new preview.",
            )
    else:
        if readme_path.exists() or readme_path.is_symlink():
            raise HTTPException(
                status_code=409,
                detail="README.md was created after preview generation. Generate a new preview.",
            )
        current_bytes = None

    backup_dir = _backup_dir(project_id, request.doc_id, create=True)
    if current_bytes is not None:
        backup_file = resolve_storage_path(backup_dir, "README.md", must_exist=False, allowed_root=BASE_DIR)
        with backup_file.open("xb") as handle:
            handle.write(current_bytes)

    manifest = {
        "project_id": project_id,
        "doc_id": request.doc_id,
        "file_name": "README.md",
        "existed_before": existing_found,
        "original_sha256": original_sha256,
        "applied_sha256": _sha256(new_bytes),
        "rolled_back": False,
    }
    _atomic_write_bytes(
        _manifest_path(backup_dir),
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        ".tmp",
    )

    try:
        if existing_found:
            _atomic_write_bytes(readme_path, new_bytes, ".devpilot-doc-tmp")
        else:
            with readme_path.open("xb") as handle:
                handle.write(new_bytes)
    except OSError as error:
        safe_log_error("Save README.md failed", error)
        raise HTTPException(status_code=500, detail=safe_error_detail("Could not save README.md", error))

    if preview_file.is_file():
        preview_file.unlink()

    return {
        "status": "success",
        "doc_id": request.doc_id,
        "project_id": project_id,
        "file_name": "README.md",
        "existed_before": existing_found,
        "backup_location": str(backup_dir),
        "files_modified": True,
        "message": (
            "README.md updated successfully. Previous version was backed up."
            if existing_found
            else "README.md created successfully."
        ),
    }


@router.post("/rollback-documentation")
async def rollback_documentation(request: RollbackDocumentationRequest):
    """Restore README.md from a verified backup or remove it if newly created."""
    project_id = normalize_project_id(request.project_id)
    try:
        backup_dir = _backup_dir(project_id, request.doc_id, create=False)
    except HTTPException as error:
        if error.status_code == 404:
            raise HTTPException(status_code=404, detail="Documentation backup not found.")
        raise

    manifest_file = _manifest_path(backup_dir)
    if not manifest_file.is_file():
        raise HTTPException(status_code=404, detail="Documentation backup metadata not found.")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=500, detail="Could not read documentation backup metadata.")

    if manifest.get("project_id") != project_id or manifest.get("doc_id") != request.doc_id:
        raise HTTPException(status_code=400, detail="Documentation backup metadata mismatch.")
    if manifest.get("rolled_back"):
        raise HTTPException(status_code=409, detail="This documentation change was already rolled back.")

    project_dir = get_project_directory(project_id)
    readme_path = resolve_project_path(project_dir, "README.md", must_exist=False)
    if not readme_path.is_file():
        raise HTTPException(status_code=409, detail="README.md no longer exists; rollback refused.")
    if _sha256(readme_path.read_bytes()) != manifest.get("applied_sha256"):
        raise HTTPException(
            status_code=409,
            detail="README.md changed after documentation was applied; rollback refused.",
        )

    if manifest.get("existed_before"):
        backup_file = resolve_storage_path(backup_dir, "README.md", must_exist=True, allowed_root=BASE_DIR)
        original_bytes = backup_file.read_bytes()
        if _sha256(original_bytes) != manifest.get("original_sha256"):
            raise HTTPException(status_code=409, detail="Documentation backup failed its integrity check.")
        _atomic_write_bytes(readme_path, original_bytes, ".devpilot-doc-rollback-tmp")
        message = "Previous README.md was restored from backup."
    else:
        readme_path.unlink()
        message = "Newly created README.md was removed."

    manifest["rolled_back"] = True
    _atomic_write_bytes(
        manifest_file,
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        ".tmp",
    )

    return {
        "status": "success",
        "project_id": project_id,
        "doc_id": request.doc_id,
        "file_name": "README.md",
        "message": message,
    }


# ==========================================
# LEGACY DIRECT ENDPOINT (PRESERVED)
# ==========================================

@router.post("/generate-documentation")
def generate_project_documentation(
    request: DocumentationRequest
):

    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(project_id)

    project_name = project_dir.name

    project_files = read_project_files(project_dir)

    documentation = generate_documentation(
        project_name,
        project_files
    )

    readme_path = resolve_project_path(
        project_dir,
        "README.md",
        must_exist=False,
    )

    try:
        readme_path.write_text(
            documentation,
            encoding="utf-8"
        )

    except OSError as error:
        safe_log_error("Save legacy README.md failed", error)
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail("Could not save README.md", error)
        )

    return {
        "status": "success",
        "project_id": project_id,
        "project_name": project_name,
        "file_name": "README.md",
        "documentation": documentation,
        "message": "Project documentation generated and saved successfully."
    }
