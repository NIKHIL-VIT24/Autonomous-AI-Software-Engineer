
import os
import sys
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .project_store import normalize_project_id, resolve_project_directory, resolve_project_path

router = APIRouter()

PROJECTS_DIR = (
    Path(__file__).resolve().parent.parent / "generated_projects"
)

RUN_TIMEOUT = 10


class RunRequest(BaseModel):
    input_data: str = ""


def get_project_directory(project_id: str) -> Path:
    return resolve_project_directory(
        project_id,
        PROJECTS_DIR,
        allow_legacy_id_directory=True,
    )


@router.post("/projects/{project_id}/run")
def run_project(project_id: str, request: RunRequest):

    project_id = normalize_project_id(project_id)
    project_directory = get_project_directory(project_id)

    main_file = resolve_project_path(project_directory, "main.py")

    if not main_file.is_file():
        raise HTTPException(
            status_code=400,
            detail="This project does not contain a main.py file."
        )

    safe_environment = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "WINDIR": os.environ.get("WINDIR", ""),
        "TEMP": os.environ.get("TEMP", ""),
        "TMP": os.environ.get("TMP", ""),
        "PYTHONIOENCODING": "utf-8",
    }

    try:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(main_file)
            ],
            cwd=str(project_directory),
            input=request.input_data,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_TIMEOUT,
            shell=False,
            env=safe_environment
        )

        return {
            "status": (
                "completed"
                if result.returncode == 0
                else "failed"
            ),
            "project_id": project_id,
            "return_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "timed_out": False,
            "message": (
                "Project executed successfully."
                if result.returncode == 0
                else "Project finished with an error."
            )
        }

    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")

        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")

        return {
            "status": "timeout",
            "project_id": project_id,
            "return_code": None,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": True,
            "message": (
                f"Execution exceeded the {RUN_TIMEOUT}-second limit."
            )
        }

    except OSError as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not start the project: {error}"
        )
