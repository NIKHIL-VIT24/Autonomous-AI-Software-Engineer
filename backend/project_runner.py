
import os
import sys
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .project_store import (
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
)
from .sandbox import build_execution_plan
from .security_utils import safe_error_detail, safe_log_error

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

    host_command = [
        sys.executable,
        "-B",
        str(main_file),
    ]
    try:
        plan = build_execution_plan(
            project_directory,
            host_command,
            docker_inner_command=["python", "-B", "/workspace/main.py"],
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error))

    try:
        result = subprocess.run(
            plan["command"],
            cwd=plan["cwd"],
            input=request.input_data,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_TIMEOUT,
            shell=False,
            env=plan["env"],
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
            "isolation_mode": plan["isolation_mode"],
            "sandboxed": plan["sandboxed"],
            "isolation_warning": plan["isolation_warning"],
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
        safe_log_error("Project runner failed to start", error)
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail("Could not start the project", error)
        )
