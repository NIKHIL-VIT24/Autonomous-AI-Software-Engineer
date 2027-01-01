"""Shared, containment-checked access to generated projects."""

import os
import re
from pathlib import Path
from typing import Iterable, Iterator

from fastapi import HTTPException


BASE_DIR = Path(__file__).resolve().parent.parent
GENERATED_PROJECTS_DIR = BASE_DIR / "generated_projects"
PROJECT_ID_PATTERN = re.compile(r"^[0-9a-fA-F]{8}$")
PROJECT_DIRECTORY_PATTERN = re.compile(r"^(.+)_([0-9a-fA-F]{8})$")

IGNORED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".ssh",
    ".aws",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
}

SENSITIVE_NAMES = {
    "credentials",
    "credentials.json",
    "credential.json",
    "secrets",
    "secrets.json",
    "secret.json",
    "service-account.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "known_hosts",
    ".npmrc",
    ".pypirc",
}
SENSITIVE_SUFFIXES = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".ppk",
    ".jks",
    ".keystore",
    ".sqlite",
    ".sqlite3",
    ".db",
}
IGNORED_SUFFIXES = {".pyc"}
SENSITIVE_NAME_PATTERN = re.compile(
    r"(^|[._-])(secrets?|credentials?|passwords?|passwd|access[_-]?tokens?|tokens?|api[_-]?keys?|private[_-]?keys?)([._-]|$)",
    re.IGNORECASE,
)


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def normalize_project_id(project_id: str) -> str:
    """Validate the existing eight-hex-character ID and canonicalize casing."""
    if not isinstance(project_id, str) or not PROJECT_ID_PATTERN.fullmatch(project_id):
        raise HTTPException(status_code=400, detail="Invalid project ID.")
    return project_id.lower()


def ensure_safe_directory(
    directory: Path | str,
    *,
    create: bool = False,
    allowed_root: Path | str | None = None,
) -> Path:
    """Resolve a storage directory, rejecting links and optional root escapes."""
    root = Path(directory)
    if _is_link(root):
        raise HTTPException(
            status_code=400,
            detail="Storage directory cannot be a symbolic link.",
        )
    allowed = None
    if allowed_root is not None:
        allowed = Path(allowed_root).resolve(strict=True)
        try:
            canonical_parent = root.parent.resolve(strict=True)
        except (OSError, RuntimeError):
            raise HTTPException(status_code=400, detail="Storage directory has an unsafe parent.")
        if not canonical_parent.is_relative_to(allowed):
            raise HTTPException(status_code=400, detail="Storage directory is outside the allowed root.")
    try:
        if create:
            root.mkdir(parents=True, exist_ok=True)
        if _is_link(root):
            raise HTTPException(
                status_code=400,
                detail="Storage directory cannot be a symbolic link.",
            )
        resolved = root.resolve(strict=True)
    except (OSError, RuntimeError):
        raise HTTPException(status_code=404, detail="Storage directory was not found.")

    if not resolved.is_dir():
        raise HTTPException(status_code=400, detail="Storage path is not a directory.")
    if allowed is not None:
        if not resolved.is_relative_to(allowed):
            raise HTTPException(status_code=400, detail="Storage directory is outside the allowed root.")
    return resolved


def canonical_projects_root(
    projects_root: Path | str | None = None,
    *,
    create: bool = False,
) -> Path:
    """Return the canonical generated-project root, optionally creating it."""
    root = ensure_safe_directory(
        projects_root or GENERATED_PROJECTS_DIR,
        create=create,
        allowed_root=BASE_DIR,
    )
    return root


def _canonical_root(projects_root: Path | str | None = None) -> Path:
    return canonical_projects_root(projects_root)


def iter_project_directories(
    projects_root: Path | str | None = None,
) -> Iterator[tuple[str, str, Path]]:
    """Yield (project name, lowercase ID, canonical directory), skipping links."""
    root = _canonical_root(projects_root)
    try:
        entries = sorted(root.iterdir(), key=lambda path: path.name.casefold())
    except OSError:
        return

    for entry in entries:
        if _is_link(entry) or not entry.is_dir():
            continue
        match = PROJECT_DIRECTORY_PATTERN.fullmatch(entry.name)
        if not match:
            continue
        try:
            resolved = entry.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not resolved.is_relative_to(root):
            continue
        yield match.group(1), match.group(2).lower(), resolved


def resolve_project_directory(
    project_id: str,
    projects_root: Path | str | None = None,
    *,
    preferred_project_name: str | None = None,
    allow_legacy_id_directory: bool = False,
) -> Path:
    """Resolve exactly one generated project whose directory ends in its ID."""
    normalized_id = normalize_project_id(project_id)
    root = _canonical_root(projects_root)
    if allow_legacy_id_directory:
        legacy_directory = root / normalized_id
        if not _is_link(legacy_directory) and legacy_directory.is_dir():
            try:
                legacy_resolved = legacy_directory.resolve(strict=True)
            except (OSError, RuntimeError):
                legacy_resolved = None
            if legacy_resolved is not None and legacy_resolved.is_relative_to(root):
                return legacy_resolved
    matches = [
        directory
        for _, candidate_id, directory in iter_project_directories(root)
        if candidate_id == normalized_id
    ]
    if not matches:
        raise HTTPException(status_code=404, detail="Project not found.")
    if len(matches) > 1:
        if preferred_project_name is not None:
            preferred = [
                directory
                for name, candidate_id, directory in iter_project_directories(root)
                if candidate_id == normalized_id
                and name.casefold() == preferred_project_name.casefold()
            ]
            if len(preferred) == 1:
                return preferred[0]
        raise HTTPException(
            status_code=409,
            detail="Multiple project folders share this ID. Please use a project with a unique ID.",
        )
    return matches[0]


def is_sensitive_project_path(path: Path) -> bool:
    """Return whether a path should be omitted from project browsing/analysis."""
    name = path.name.casefold()
    if name.startswith(".env") or name in SENSITIVE_NAMES:
        return True
    if SENSITIVE_NAME_PATTERN.search(name):
        return True
    if path.suffix.casefold() in SENSITIVE_SUFFIXES:
        return True
    if "private_key" in name or "private-key" in name:
        return True
    return False


def resolve_project_path(
    project_directory: Path | str,
    relative_path: str | Path,
    *,
    must_exist: bool = True,
) -> Path:
    """Resolve a project-relative path while rejecting links and escapes."""
    root = Path(project_directory).resolve(strict=True)
    return _resolve_path_under_root(root, relative_path, must_exist=must_exist)


def resolve_storage_path(
    storage_directory: Path | str,
    relative_path: str | Path,
    *,
    must_exist: bool = True,
    allowed_root: Path | str | None = None,
) -> Path:
    """Resolve a file below an existing, non-linked storage directory."""
    root = ensure_safe_directory(
        storage_directory,
        allowed_root=allowed_root,
    )
    return _resolve_path_under_root(root, relative_path, must_exist=must_exist)


def _resolve_path_under_root(
    root: Path,
    relative_path: str | Path,
    *,
    must_exist: bool,
) -> Path:
    value = str(relative_path).replace("\\", "/")
    relative = Path(value)
    if (
        not value
        or relative.is_absolute()
        or ".." in relative.parts
        or ":" in value
        or "\x00" in value
    ):
        raise HTTPException(status_code=400, detail="Invalid project file path.")

    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        if _is_link(candidate):
            raise HTTPException(
                status_code=400,
                detail="Symbolic links are not allowed in project paths.",
            )

    try:
        resolved = candidate.resolve(strict=must_exist)
    except FileNotFoundError:
        if must_exist:
            raise HTTPException(status_code=404, detail="Project file not found.")
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError):
        raise HTTPException(status_code=400, detail="Invalid project file path.")

    if not resolved.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Project path is outside the selected project.")
    return resolved


def iter_project_files(
    project_directory: Path | str,
    *,
    suffixes: Iterable[str] | None = None,
) -> Iterator[Path]:
    """Yield regular, non-sensitive files contained within a project."""
    root = Path(project_directory).resolve(strict=True)
    allowed_suffixes = (
        {suffix.casefold() for suffix in suffixes}
        if suffixes is not None
        else None
    )

    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name
            for name in directories
            if name.casefold() not in IGNORED_DIRECTORIES
            and not name.startswith(".")
            and not is_sensitive_project_path(Path(name))
            and not _is_link(current_path / name)
        ]

        for filename in filenames:
            candidate = current_path / filename
            if _is_link(candidate) or is_sensitive_project_path(candidate):
                continue
            if candidate.suffix.casefold() in IGNORED_SUFFIXES:
                continue
            if allowed_suffixes is not None and candidate.suffix.casefold() not in allowed_suffixes:
                continue
            try:
                resolved = candidate.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            yield resolved


def enumerate_project_files(
    project_directory: Path | str,
    *,
    suffixes: Iterable[str] | None = None,
) -> list[Path]:
    """Return safe files in stable relative-path order."""
    root = Path(project_directory).resolve(strict=True)
    return sorted(
        iter_project_files(root, suffixes=suffixes),
        key=lambda path: path.relative_to(root).as_posix().casefold(),
    )


def safe_subprocess_env() -> dict[str, str]:
    """Return a minimal environment allowlist for untrusted child processes.

    Prevents leaking application secrets such as GEMINI_API_KEY, GitHub OAuth
    credentials, encryption keys, or session config into generated code or tests.
    """
    allowed_keys = (
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
    )
    env = {
        key: os.environ[key]
        for key in allowed_keys
        if key in os.environ
    }
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def directory_tree_contains_link(directory: Path | str) -> bool:
    """Check a tree without following links (useful before invoking pytest)."""
    root = Path(directory)
    if _is_link(root):
        return True
    if not root.is_dir():
        return False
    for current, directories, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        if any(_is_link(current_path / name) for name in directories):
            return True
        if any(_is_link(current_path / name) for name in filenames):
            return True
    return False
