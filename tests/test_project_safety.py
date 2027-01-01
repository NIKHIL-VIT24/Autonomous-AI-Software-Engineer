import asyncio
import json

import pytest
from fastapi import HTTPException

from backend import auto_repair, main, project_store


@pytest.fixture
def isolated_project_storage(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    backups_root = tmp_path / "repair_backups"
    previews_root = tmp_path / "repair_previews"
    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(auto_repair, "BASE_DIR", tmp_path)
    monkeypatch.setattr(auto_repair, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(auto_repair, "BACKUPS_DIR", backups_root)
    monkeypatch.setattr(auto_repair, "PREVIEWS_DIR", previews_root)
    monkeypatch.setattr(main, "GENERATED_PROJECTS_DIR", projects_root)
    return projects_root, backups_root, previews_root


class FakeGeminiModels:
    def __init__(self, response):
        self.response = response

    def generate_content(self, **kwargs):
        return type("FakeResponse", (), {"text": json.dumps(self.response)})()


class FakeGeminiClient:
    def __init__(self, response):
        self.models = FakeGeminiModels(response)


def test_generation_rejects_path_traversal_without_writing_outside(
    isolated_project_storage, monkeypatch, tmp_path
):
    projects_root, _, _ = isolated_project_storage
    fake = FakeGeminiClient(
        {
            "project_name": "safe_project",
            "files": [{"path": "../outside.py", "content": "secret = True"}],
        }
    )
    monkeypatch.setattr(main.ai_client, "generate_content", fake.models.generate_content)
    outside_file = tmp_path / "outside.py"

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.generate_project(main.TaskRequest(task="test task")))

    assert error.value.status_code == 422
    assert not outside_file.exists()
    assert list(projects_root.iterdir()) == []


def test_generation_rejects_sensitive_credential_paths(
    isolated_project_storage, monkeypatch
):
    projects_root, _, _ = isolated_project_storage
    fake = FakeGeminiClient(
        {
            "project_name": "safe_project",
            "files": [{"path": "config/api_keys.txt", "content": "secret"}],
        }
    )
    monkeypatch.setattr(main.ai_client, "generate_content", fake.models.generate_content)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.generate_project(main.TaskRequest(task="test task")))

    assert error.value.status_code == 422
    assert list(projects_root.iterdir()) == []


def test_generation_rejects_generated_projects_root_symlink(
    isolated_project_storage, monkeypatch, tmp_path
):
    _, _, _ = isolated_project_storage
    outside_root = tmp_path / "outside_projects"
    outside_root.mkdir()
    linked_root = tmp_path / "generated_projects_link"
    try:
        linked_root.symlink_to(outside_root, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")

    monkeypatch.setattr(main, "GENERATED_PROJECTS_DIR", linked_root)
    monkeypatch.setattr(
        main,
        "client",
        FakeGeminiClient(
            {"project_name": "safe_project", "files": [{"path": "main.py", "content": "pass\n"}]}
        ),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.generate_project(main.TaskRequest(task="test task")))

    assert error.value.status_code == 400
    assert list(outside_root.iterdir()) == []


def test_repair_safe_file_rejects_path_traversal(isolated_project_storage, tmp_path):
    project_dir = tmp_path / "generated_projects" / "sample_deadbeef"
    project_dir.mkdir(parents=True)
    outside_file = tmp_path / "outside.py"
    outside_file.write_text("outside = True\n", encoding="utf-8")

    with pytest.raises(ValueError):
        auto_repair.get_safe_file(project_dir, "../outside.py")

    assert outside_file.read_text(encoding="utf-8") == "outside = True\n"


def test_apply_repair_rejects_tampered_traversal_preview(
    isolated_project_storage, tmp_path
):
    project_dir = tmp_path / "generated_projects" / "sample_deadbeef"
    project_dir.mkdir(parents=True)
    (project_dir / "main.py").write_text("print('original')\n", encoding="utf-8")
    outside_file = tmp_path / "outside.py"
    outside_file.write_text("outside = True\n", encoding="utf-8")
    repair_id = "a" * 32
    auto_repair.save_preview(
        repair_id,
        {
            "project_id": "deadbeef",
            "project_dir": str(project_dir.resolve()),
            "summary": "test traversal protection",
            "changes": [
                {
                    "path": "../outside.py",
                    "content": "outside = False\n",
                    "original_sha256": auto_repair.calculate_hash(outside_file.read_bytes()),
                }
            ],
        },
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auto_repair.apply_repair(
                auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
            )
        )

    assert error.value.status_code == 400
    assert outside_file.read_text(encoding="utf-8") == "outside = True\n"
    assert (project_dir / "main.py").read_text(encoding="utf-8") == "print('original')\n"


def test_rollback_rejects_tampered_traversal_manifest(
    isolated_project_storage, tmp_path
):
    project_dir = tmp_path / "generated_projects" / "sample_deadbeef"
    project_dir.mkdir(parents=True)
    (project_dir / "main.py").write_text("print('current')\n", encoding="utf-8")
    outside_file = tmp_path / "outside.py"
    outside_file.write_text("outside = True\n", encoding="utf-8")

    repair_id = "b" * 32
    backup_dir = tmp_path / "repair_backups" / "deadbeef" / repair_id
    backup_dir.mkdir(parents=True)
    auto_repair.save_backup_manifest(
        backup_dir,
        {
            "project_id": "deadbeef",
            "repair_id": repair_id,
            "files": [
                {
                    "path": "../outside.py",
                    "original_sha256": auto_repair.calculate_hash(b"old"),
                    "applied_sha256": auto_repair.calculate_hash(outside_file.read_bytes()),
                }
            ],
            "verification": {"status": "failed"},
            "rollback": {"status": "not_started"},
        },
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auto_repair.rollback_repair(
                auto_repair.RollbackRepairRequest(
                    project_id="deadbeef",
                    repair_id=repair_id,
                )
            )
        )

    assert error.value.status_code == 400
    assert outside_file.read_text(encoding="utf-8") == "outside = True\n"


def test_repair_preview_temp_symlink_cannot_write_outside(
    isolated_project_storage, tmp_path
):
    _, _, previews_root = isolated_project_storage
    previews_root.mkdir()
    repair_id = "c" * 32
    outside_file = tmp_path / "outside.json"
    outside_file.write_text("unchanged", encoding="utf-8")
    try:
        (previews_root / f"{repair_id}.tmp").symlink_to(outside_file)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")

    with pytest.raises(HTTPException):
        auto_repair.save_preview(repair_id, {"project_id": "deadbeef"})

    assert outside_file.read_text(encoding="utf-8") == "unchanged"


def test_repair_preview_root_symlink_is_rejected(
    isolated_project_storage, tmp_path, monkeypatch
):
    _, _, _ = isolated_project_storage
    outside_root = tmp_path / "outside_previews"
    outside_root.mkdir()
    linked_root = tmp_path / "preview_link"
    try:
        linked_root.symlink_to(outside_root, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")
    monkeypatch.setattr(auto_repair, "PREVIEWS_DIR", linked_root)

    with pytest.raises(HTTPException) as error:
        auto_repair.save_preview("e" * 32, {"project_id": "deadbeef"})

    assert error.value.status_code == 400
    assert list(outside_root.iterdir()) == []


def test_repair_backup_root_symlink_is_rejected(
    isolated_project_storage, tmp_path, monkeypatch
):
    _, _, _ = isolated_project_storage
    outside_root = tmp_path / "outside_backups"
    outside_root.mkdir()
    linked_root = tmp_path / "backup_link"
    try:
        linked_root.symlink_to(outside_root, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")
    monkeypatch.setattr(auto_repair, "BACKUPS_DIR", linked_root)

    with pytest.raises(HTTPException) as error:
        auto_repair.get_backup_directory("deadbeef", "d" * 32)

    assert error.value.status_code == 400
    assert list(outside_root.iterdir()) == []


def test_repair_source_symlink_escape_is_not_enumerated(
    isolated_project_storage, tmp_path
):
    project_dir = tmp_path / "generated_projects" / "sample_deadbeef"
    outside_dir = tmp_path / "outside"
    project_dir.mkdir(parents=True)
    outside_dir.mkdir()
    outside_file = outside_dir / "secret.py"
    outside_file.write_text("secret = True\n", encoding="utf-8")
    try:
        (project_dir / "linked.py").symlink_to(outside_file)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Symlinks are unavailable in this environment: {error}")

    assert auto_repair.read_project_sources(project_dir) == []
    with pytest.raises(ValueError):
        auto_repair.get_safe_file(project_dir, "linked.py")
    assert outside_file.read_text(encoding="utf-8") == "secret = True\n"
