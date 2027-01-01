from pathlib import Path

import pytest
from fastapi import HTTPException

from backend import project_store
from backend.project_store import (
    enumerate_project_files,
    normalize_project_id,
    resolve_project_directory,
    resolve_project_path,
)


def test_valid_project_ids_are_normalized_to_lowercase():
    assert normalize_project_id("a1B2c3D4") == "a1b2c3d4"
    assert normalize_project_id("deadbeef") == "deadbeef"


@pytest.mark.parametrize("project_id", ["", "1234567", "123456789", "gggggggg", "1234/678"])
def test_invalid_project_ids_are_rejected(project_id):
    with pytest.raises(HTTPException) as error:
        normalize_project_id(project_id)
    assert error.value.status_code == 400


def test_project_directory_resolution_is_case_insensitive_and_contained(tmp_path, monkeypatch):
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    projects_root = tmp_path / "generated_projects"
    project = projects_root / "sample_A1B2C3D4"
    project.mkdir(parents=True)

    assert resolve_project_directory("a1b2c3d4", projects_root) == project.resolve()
    assert resolve_project_directory("A1B2C3D4", projects_root) == project.resolve()


def test_project_path_traversal_is_rejected(tmp_path):
    project = tmp_path / "project_deadbeef"
    project.mkdir()

    with pytest.raises(HTTPException) as error:
        resolve_project_path(project, "../outside.txt", must_exist=False)
    assert error.value.status_code == 400


def test_project_file_enumeration_excludes_sensitive_files(tmp_path):
    project = tmp_path / "project_deadbeef"
    project.mkdir()
    (project / "main.py").write_text("print('ok')", encoding="utf-8")
    (project / ".env").write_text("TOKEN=secret", encoding="utf-8")
    (project / ".env.production").write_text("TOKEN=secret", encoding="utf-8")
    (project / "credentials.json").write_text("{}", encoding="utf-8")
    (project / "api_keys.txt").write_text("api key", encoding="utf-8")
    (project / "id_rsa").write_text("private", encoding="utf-8")
    (project / "server.pem").write_text("private", encoding="utf-8")
    (project / "database.sqlite3").write_text("data", encoding="utf-8")
    secret_directory = project / "credentials"
    secret_directory.mkdir()
    (secret_directory / "cloud.json").write_text("{}", encoding="utf-8")

    paths = enumerate_project_files(project)

    assert [path.relative_to(project).as_posix() for path in paths] == ["main.py"]


def test_project_file_enumeration_rejects_symlink_escapes(tmp_path):
    project = tmp_path / "project_deadbeef"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (outside / "secret.py").write_text("secret = True", encoding="utf-8")

    try:
        (project / "linked.py").symlink_to(outside / "secret.py")
        (project / "linked_dir").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")

    assert enumerate_project_files(project) == []
    with pytest.raises(HTTPException) as error:
        resolve_project_path(project, "linked.py")
    assert error.value.status_code == 400
    with pytest.raises(HTTPException) as error:
        resolve_project_path(project, "linked_dir/secret.py")
    assert error.value.status_code == 400


def test_project_directory_symlink_is_not_resolved(tmp_path, monkeypatch):
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    projects_root = tmp_path / "generated_projects"
    outside = tmp_path / "outside_deadbeef"
    projects_root.mkdir()
    outside.mkdir()
    try:
        (projects_root / "linked_deadbeef").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")

    with pytest.raises(HTTPException) as error:
        resolve_project_directory("deadbeef", projects_root)
    assert error.value.status_code == 404
