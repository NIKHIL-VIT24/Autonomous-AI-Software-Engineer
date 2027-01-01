"""Execution isolation helper for generated projects and untrusted test suites.

Supports hardened Docker-based container isolation when Docker is installed and
reachable (opt-in or automatic via ``DEVPILOT_SANDBOX_MODE=auto|docker|subprocess``).
When Docker is unavailable, falls back to a host subprocess with a stripped
environment allowlist (``safe_subprocess_env``). Host subprocess execution is
**NOT** a secure sandbox; callers always receive explicit ``isolation_mode`` and
``sandboxed`` metadata so the UI and API never misrepresent execution safety.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .project_store import safe_subprocess_env


DEFAULT_DOCKER_IMAGE = os.getenv("DEVPILOT_SANDBOX_IMAGE", "python:3.12-slim")
DEFAULT_MEMORY_LIMIT = os.getenv("DEVPILOT_SANDBOX_MEMORY", "256m")
DEFAULT_CPU_LIMIT = os.getenv("DEVPILOT_SANDBOX_CPUS", "0.5")
DEFAULT_PIDS_LIMIT = int(os.getenv("DEVPILOT_SANDBOX_PIDS_LIMIT", "64"))

_DOCKER_CACHE_TTL_SECONDS = 30.0
_docker_status_cache: tuple[float, bool] | None = None


def reset_docker_cache() -> None:
    """Clear the cached Docker availability check (useful for tests)."""
    global _docker_status_cache
    _docker_status_cache = None


def get_sandbox_mode() -> str:
    mode = os.getenv("DEVPILOT_SANDBOX_MODE", "auto").strip().lower()
    if mode in {"auto", "docker", "subprocess"}:
        return mode
    return "auto"


def is_docker_available() -> bool:
    """Check whether the Docker CLI is installed and the daemon responds."""
    global _docker_status_cache
    now = time.monotonic()
    if _docker_status_cache is not None and (now - _docker_status_cache[0]) < _DOCKER_CACHE_TTL_SECONDS:
        return _docker_status_cache[1]

    docker_bin = shutil.which("docker")
    if not docker_bin:
        _docker_status_cache = (now, False)
        return False
    try:
        probe = subprocess.run(
            [docker_bin, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            env=safe_subprocess_env(),
        )
        available = probe.returncode == 0 and bool(probe.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        available = False
    _docker_status_cache = (now, available)
    return available


def get_isolation_status() -> dict[str, Any]:
    """Return honest runtime isolation metadata (never claims subprocess is sandboxed)."""
    mode = get_sandbox_mode()
    docker_ready = False if mode == "subprocess" else is_docker_available()
    will_use_docker = (mode == "docker" and docker_ready) or (mode == "auto" and docker_ready)
    return {
        "configured_mode": mode,
        "docker_available": docker_ready,
        "active_isolation_mode": "docker" if will_use_docker else "subprocess_fallback",
        "sandboxed": will_use_docker,
        "docker_image": DEFAULT_DOCKER_IMAGE,
        "memory_limit": DEFAULT_MEMORY_LIMIT,
        "cpu_limit": DEFAULT_CPU_LIMIT,
        "pids_limit": DEFAULT_PIDS_LIMIT,
        "warning": (
            None
            if will_use_docker
            else "Docker is unavailable or disabled. Code and tests run on the host OS with a stripped env allowlist, NOT in a secure sandbox."
        ),
    }


def build_docker_command(
    project_dir: Path,
    inner_command: list[str],
    *,
    image: str | None = None,
    docker_bin: str = "docker",
) -> list[str]:
    """Build a hardened Docker invocation mounting only ``project_dir``."""
    resolved_dir = Path(project_dir).resolve(strict=True)
    return [
        docker_bin,
        "run",
        "--rm",
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:size=64m,noexec,nosuid",
        f"--memory={DEFAULT_MEMORY_LIMIT}",
        f"--cpus={DEFAULT_CPU_LIMIT}",
        f"--pids-limit={DEFAULT_PIDS_LIMIT}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user",
        "65534:65534",
        "-e",
        "PYTHONIOENCODING=utf-8",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-e",
        "PYTHONNOUSERSITE=1",
        "-v",
        f"{resolved_dir}:/workspace:rw",
        "-w",
        "/workspace",
        image or DEFAULT_DOCKER_IMAGE,
        *inner_command,
    ]


def build_execution_plan(
    project_dir: Path,
    host_command: list[str],
    *,
    docker_inner_command: list[str] | None = None,
) -> dict[str, Any]:
    """Choose Docker isolation when enabled/available, else explicit subprocess fallback."""
    mode = get_sandbox_mode()
    if mode in {"auto", "docker"} and is_docker_available():
        docker_bin = shutil.which("docker") or "docker"
        inner = docker_inner_command or ["python", *host_command[1:]]
        return {
            "command": build_docker_command(project_dir, inner, docker_bin=docker_bin),
            "cwd": None,
            "env": safe_subprocess_env(),
            "isolation_mode": "docker",
            "sandboxed": True,
            "isolation_warning": None,
        }
    if mode == "docker":
        raise RuntimeError(
            "DEVPILOT_SANDBOX_MODE=docker requires Docker, but Docker is unavailable."
        )
    return {
        "command": host_command,
        "cwd": str(project_dir),
        "env": safe_subprocess_env(),
        "isolation_mode": "subprocess_fallback",
        "sandboxed": False,
        "isolation_warning": (
            "Executed on host OS with stripped environment allowlist; not a secure sandbox."
        ),
    }


def python_executable() -> str:
    return sys.executable
