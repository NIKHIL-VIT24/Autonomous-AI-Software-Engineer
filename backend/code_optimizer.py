
import os
import ast
import json
import shutil
import uuid

from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from google import genai
from google.genai import types
from .project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
)


# ==========================================
# 1. CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"

MODEL_NAME = "gemini-3.5-flash-lite"

api_key = os.getenv("GEMINI_API_KEY")


client = (
    genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(
                initial_delay=1.0,
                attempts=5,
                http_status_codes=[
                    408,
                    429,
                    500,
                    502,
                    503,
                    504
                ]
            ),
            timeout=120 * 1000
        )
    )
    if api_key
    else None
)


router = APIRouter()

# Store optimization previews until approval.
pending_optimizations = {}


# ==========================================
# 2. REQUEST MODELS
# ==========================================

class OptimizationRequest(BaseModel):
    project_id: str = Field(
        ...,
        min_length=8,
        max_length=8
    )


class ApplyOptimizationRequest(BaseModel):
    project_id: str = Field(
        ...,
        min_length=8,
        max_length=8
    )

    approved: bool


# ==========================================
# 3. PROJECT DIRECTORY
# ==========================================

def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(project_id, GENERATED_PROJECTS_DIR)


# ==========================================
# 4. READ PROJECT SOURCE FILES
# ==========================================

def read_source_files(project_dir: Path):

    source_files = {}

    ignored = {
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".git",
        "tests",
        "optimization_backups"
    }

    allowed_extensions = {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".html",
        ".css"
    }

    for file_path in enumerate_project_files(
        project_dir,
        suffixes=allowed_extensions,
    ):
        if any(
            part in ignored
            for part in file_path.relative_to(project_dir).parts
        ):
            continue

        if file_path.name.endswith(".pre_optimization"):
            continue

        try:
            relative_path = str(
                file_path.relative_to(project_dir)
            )

            content = file_path.read_text(
                encoding="utf-8",
                errors="replace"
            )

            source_files[relative_path] = content[:20000]

        except OSError:
            continue

    if not source_files:
        raise HTTPException(
            status_code=400,
            detail="No supported source files found."
        )

    return source_files


# ==========================================
# 5. VALIDATE OPTIMIZED FILES
# ==========================================

def validate_optimized_files(optimized_files):

    if not isinstance(optimized_files, dict):
        raise ValueError("Invalid optimized files format.")

    validated = {}

    allowed_extensions = {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".html",
        ".css"
    }

    for file_name, content in optimized_files.items():

        if not isinstance(file_name, str):
            raise ValueError("Invalid file name.")

        relative_path = Path(file_name)

        # Only allow files directly inside the project folder.
        if (
            relative_path.is_absolute()
            or ".." in relative_path.parts
            or len(relative_path.parts) != 1
            or relative_path.suffix.lower() not in allowed_extensions
        ):
            raise ValueError(
                f"Unsupported file path: {file_name}"
            )

        if not isinstance(content, str) or not content.strip():
            raise ValueError(
                f"Empty optimized content: {file_name}"
            )

        # Validate Python syntax.
        if relative_path.suffix.lower() == ".py":

            try:
                ast.parse(content)

            except SyntaxError as error:
                raise ValueError(
                    f"Invalid Python syntax in {file_name}: {error}"
                )

        validated[file_name] = content

    return validated


# ==========================================
# 6. REMOVE WHITESPACE-ONLY CHANGES
# ==========================================

def filter_meaningful_changes(source_files, optimized_files):

    meaningful_changes = {}

    for file_name, new_content in optimized_files.items():

        original_content = source_files.get(file_name)

        if original_content is None:
            raise ValueError(
                f"AI returned an unknown file: {file_name}"
            )

        # Ignore trailing whitespace and outer blank lines.
        original_normalized = "\n".join(
            line.rstrip()
            for line in original_content.splitlines()
        ).strip()

        new_normalized = "\n".join(
            line.rstrip()
            for line in new_content.splitlines()
        ).strip()

        if original_normalized != new_normalized:

            meaningful_changes[file_name] = new_content

    return meaningful_changes


# ==========================================
# 7. AI CODE OPTIMIZATION
# ==========================================

def optimize_project(source_files):

    if not client:
        raise HTTPException(
            status_code=500,
            detail="Gemini API key is not configured."
        )

    prompt = f"""
You are a senior software performance engineer.

Analyze the following project source files.

SOURCE FILES:

{json.dumps(source_files, indent=2)}

YOUR TASKS:

1. Identify inefficient or repetitive code.
2. Improve readability and maintainability.
3. Improve performance where genuinely possible.
4. Preserve all existing functionality.
5. Do not remove features.
6. Do not introduce unnecessary dependencies.
7. Do not change the application's intended behavior.
8. Return only files that genuinely need optimization.
9. Do not make formatting-only or whitespace-only changes.
10. Do not change code just to make it look different.

Return valid JSON in this exact structure:

{{
    "analysis": "Explain the problems and improvements.",
    "optimized_files": {{
        "filename.py": "Complete optimized source code"
    }}
}}

IMPORTANT:

- Return complete file contents, not partial snippets.
- Do not use Markdown code fences.
- Do not invent performance improvements.
- Preserve existing function names and interfaces.
- If no meaningful changes are useful, return an empty optimized_files object.
"""

    try:

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.2,
                response_mime_type="application/json"
            )
        )

        if not response.text:
            raise ValueError(
                "Gemini returned an empty response."
            )

        result = json.loads(response.text)

        analysis = result.get("analysis", "")
        optimized_files = result.get("optimized_files", {})

        if not isinstance(analysis, str):
            raise ValueError(
                "Invalid optimization analysis."
            )

        if not isinstance(optimized_files, dict):
            raise ValueError(
                "Invalid optimized files format."
            )

        # Validate only when Gemini returns files.
        if optimized_files:

            optimized_files = validate_optimized_files(
                optimized_files
            )

            # Remove meaningless changes.
            optimized_files = filter_meaningful_changes(
                source_files,
                optimized_files
            )

        return analysis, optimized_files

    except HTTPException:
        raise

    except Exception as error:

        raise HTTPException(
            status_code=500,
            detail=f"AI optimization failed: {str(error)}"
        )


# ==========================================
# 8. GENERATE OPTIMIZATION PREVIEW
# ==========================================

@router.post("/optimize-code")
def generate_optimization(request: OptimizationRequest):

    project_id = normalize_project_id(request.project_id)
    project_dir = get_project_directory(
        project_id
    )

    source_files = read_source_files(project_dir)

    analysis, optimized_files = optimize_project(
        source_files
    )

    # No meaningful changes found.
    if not optimized_files:

        pending_optimizations.pop(
            project_id,
            None
        )

        return {
            "status": "no_changes",
            "project_id": project_id,
            "analysis": analysis,
            "files_changed": [],
            "preview": {},
            "message": "No meaningful optimizations were identified."
        }

    # Save preview for later approval.
    pending_optimizations[project_id] = {
        "project_dir": str(project_dir.resolve()),
        "files": optimized_files,
        "original_files": {
            file_name: source_files[file_name]
            for file_name in optimized_files
        }
    }

    preview = {}

    for file_name, new_content in optimized_files.items():

        old_content = source_files.get(
            file_name,
            ""
        )

        preview[file_name] = {
            "original_code": old_content,
            "optimized_code": new_content
        }

    return {
        "status": "preview_ready",
        "project_id": project_id,
        "analysis": analysis,
        "files_changed": list(optimized_files.keys()),
        "preview": preview,
        "message": "Optimization preview generated. Review before applying."
    }


# ==========================================
# 9. APPLY APPROVED OPTIMIZATION
# ==========================================

@router.post("/apply-optimization")
def apply_optimization(request: ApplyOptimizationRequest):

    project_id = normalize_project_id(request.project_id)

    # User rejected the optimization.
    if not request.approved:

        pending_optimizations.pop(
            project_id,
            None
        )

        return {
            "status": "cancelled",
            "message": "Optimization was not applied."
        }

    pending = pending_optimizations.get(
        project_id
    )

    if not pending:
        raise HTTPException(
            status_code=404,
            detail="No pending optimization found. Generate a new preview."
        )

    project_dir = get_project_directory(
        project_id
    )

    if str(project_dir.resolve()) != pending["project_dir"]:

        raise HTTPException(
            status_code=400,
            detail="Project directory changed. Generate a new preview."
        )

    # Make sure the original files have not changed
    # since the optimization preview was generated.
    for file_name, original_content in pending["original_files"].items():

        target = resolve_project_path(project_dir, file_name)

        if not target.is_file():
            raise HTTPException(
                status_code=409,
                detail=f"{file_name} no longer exists. Generate a new preview."
            )

        current_content = target.read_text(
            encoding="utf-8",
            errors="replace"
        )

        if current_content != original_content:

            raise HTTPException(
                status_code=409,
                detail=f"{file_name} changed after preview generation. Generate a new preview."
            )

    backup_name = resolve_project_path(
        project_dir,
        f"optimization_backups/backup_{uuid.uuid4().hex[:8]}",
        must_exist=False,
    )

    backed_up_files = []
    newly_created_files = []

    try:

        backup_name.mkdir(
            parents=True,
            exist_ok=False
        )

        # Back up all original files first.
        for file_name in pending["files"]:

            target = resolve_project_path(project_dir, file_name)

            if target.exists():

                backup_file = resolve_project_path(
                    backup_name,
                    file_name,
                    must_exist=False,
                )
                backup_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup_file)

                backed_up_files.append(file_name)

            else:
                newly_created_files.append(file_name)

        # Apply approved optimized code.
        for file_name, content in pending["files"].items():

            target = resolve_project_path(project_dir, file_name, must_exist=False)

            target.write_text(
                content,
                encoding="utf-8"
            )

        pending_optimizations.pop(
            project_id,
            None
        )

        return {
            "status": "success",
            "project_id": project_id,
            "files_modified": list(pending["files"].keys()),
            "backup_location": str(
                backup_name.relative_to(project_dir)
            ),
            "message": "Approved optimizations applied successfully."
        }

    except Exception as error:

        # Restore original files if an operation fails.
        for file_name in backed_up_files:

            backup_file = resolve_project_path(
                backup_name,
                file_name,
                must_exist=False,
            )

            if backup_file.exists():

                    target = resolve_project_path(project_dir, file_name)
                    shutil.copy2(backup_file, target)

        # Remove files that were newly created.
        for file_name in newly_created_files:

            target = resolve_project_path(
                project_dir,
                file_name,
                must_exist=False,
            )

            if target.exists():
                target.unlink()

        raise HTTPException(
            status_code=500,
            detail=f"Could not apply optimization: {str(error)}"
        )
