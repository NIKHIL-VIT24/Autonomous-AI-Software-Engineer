
import os
import re
import json
from pathlib import Path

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
# CONFIGURATION
# ==========================================

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent
GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"

MODEL_NAME = "gemini-3.5-flash-lite"

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("GEMINI_API_KEY")

client = genai.Client(api_key=api_key) if api_key else None


# ==========================================
# REQUEST MODEL
# ==========================================

class DocumentationRequest(BaseModel):
    project_id: str = Field(
        ...,
        description="Eight-character generated project ID"
    )


# ==========================================
# PROJECT DIRECTORY
# ==========================================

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

    if not client:
        raise HTTPException(
            status_code=500,
            detail="Gemini API key is not configured."
        )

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
        response = client.models.generate_content(
            model=MODEL_NAME,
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

        return documentation.strip()

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Documentation generation failed: {str(error)}"
        )


# ==========================================
# API ENDPOINT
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
        raise HTTPException(
            status_code=500,
            detail=f"Could not save README.md: {str(error)}"
        )

    return {
        "status": "success",
        "project_id": project_id,
        "project_name": project_name,
        "file_name": "README.md",
        "documentation": documentation,
        "message": "Project documentation generated and saved successfully."
    }
