"""P2 backend tests for safe preview/apply/rollback documentation endpoints."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import ai_client, documentation_generator, project_store


@pytest.fixture
def isolated_doc_storage(tmp_path, monkeypatch):
    projects_root = tmp_path / "generated_projects"
    previews_root = tmp_path / "documentation_previews"
    backups_root = tmp_path / "documentation_backups"
    project_dir = projects_root / "doc_demo_deadbeef"
    project_dir.mkdir(parents=True)
    (project_dir / "main.py").write_text("print('hi')\n", encoding="utf-8")

    monkeypatch.setattr(project_store, "BASE_DIR", tmp_path)
    monkeypatch.setattr(documentation_generator, "BASE_DIR", tmp_path)
    monkeypatch.setattr(documentation_generator, "GENERATED_PROJECTS_DIR", projects_root)
    monkeypatch.setattr(documentation_generator, "DOC_PREVIEWS_DIR", previews_root)
    monkeypatch.setattr(documentation_generator, "DOC_BACKUPS_DIR", backups_root)
    monkeypatch.setattr(
        ai_client,
        "generate_content",
        lambda **kwargs: SimpleNamespace(text="# Generated Docs\n\nUpdated README.\n"),
    )
    return {
        "project_id": "deadbeef",
        "project_dir": project_dir,
        "previews_root": previews_root,
        "backups_root": backups_root,
    }


def test_documentation_preview_does_not_modify_existing_readme(isolated_doc_storage):
    readme = isolated_doc_storage["project_dir"] / "README.md"
    readme.write_text("# Old README\n", encoding="utf-8")

    preview = asyncio.run(
        documentation_generator.generate_documentation_preview(
            documentation_generator.DocumentationRequest(project_id="deadbeef")
        )
    )

    assert preview["status"] == "preview_ready"
    assert preview["files_modified"] is False
    assert preview["existing_readme_found"] is True
    assert preview["original_content"].replace("\r\n", "\n") == "# Old README\n"
    assert readme.read_text(encoding="utf-8") == "# Old README\n"


def test_documentation_cancel_discards_preview_without_changes(isolated_doc_storage):
    preview = asyncio.run(
        documentation_generator.generate_documentation_preview(
            documentation_generator.DocumentationRequest(project_id="deadbeef")
        )
    )
    result = asyncio.run(
        documentation_generator.apply_documentation(
            documentation_generator.ApplyDocumentationRequest(
                doc_id=preview["doc_id"],
                approved=False,
            )
        )
    )
    assert result["status"] == "cancelled"
    assert result["files_modified"] is False
    assert not (isolated_doc_storage["project_dir"] / "README.md").exists()


def test_documentation_apply_backs_up_and_rollback_restores_existing_readme(isolated_doc_storage):
    readme = isolated_doc_storage["project_dir"] / "README.md"
    readme.write_text("# Original README\n", encoding="utf-8")

    preview = asyncio.run(
        documentation_generator.generate_documentation_preview(
            documentation_generator.DocumentationRequest(project_id="deadbeef")
        )
    )
    applied = asyncio.run(
        documentation_generator.apply_documentation(
            documentation_generator.ApplyDocumentationRequest(
                doc_id=preview["doc_id"],
                approved=True,
            )
        )
    )
    assert applied["status"] == "success"
    assert applied["existed_before"] is True
    assert "# Generated Docs" in readme.read_text(encoding="utf-8")

    rolled_back = asyncio.run(
        documentation_generator.rollback_documentation(
            documentation_generator.RollbackDocumentationRequest(
                project_id="deadbeef",
                doc_id=preview["doc_id"],
            )
        )
    )
    assert rolled_back["status"] == "success"
    assert readme.read_text(encoding="utf-8") == "# Original README\n"


def test_documentation_apply_rejects_stale_readme_conflict(isolated_doc_storage):
    readme = isolated_doc_storage["project_dir"] / "README.md"
    readme.write_text("# Version 1\n", encoding="utf-8")

    preview = asyncio.run(
        documentation_generator.generate_documentation_preview(
            documentation_generator.DocumentationRequest(project_id="deadbeef")
        )
    )
    readme.write_text("# Modified externally\n", encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            documentation_generator.apply_documentation(
                documentation_generator.ApplyDocumentationRequest(
                    doc_id=preview["doc_id"],
                    approved=True,
                )
            )
        )
    assert exc.value.status_code == 409
    assert readme.read_text(encoding="utf-8") == "# Modified externally\n"


def test_documentation_rollback_removes_newly_created_readme(isolated_doc_storage):
    readme = isolated_doc_storage["project_dir"] / "README.md"
    assert not readme.exists()

    preview = asyncio.run(
        documentation_generator.generate_documentation_preview(
            documentation_generator.DocumentationRequest(project_id="deadbeef")
        )
    )
    applied = asyncio.run(
        documentation_generator.apply_documentation(
            documentation_generator.ApplyDocumentationRequest(
                doc_id=preview["doc_id"],
                approved=True,
            )
        )
    )
    assert applied["existed_before"] is False
    assert readme.is_file()

    rolled_back = asyncio.run(
        documentation_generator.rollback_documentation(
            documentation_generator.RollbackDocumentationRequest(
                project_id="deadbeef",
                doc_id=preview["doc_id"],
            )
        )
    )
    assert rolled_back["status"] == "success"
    assert not readme.exists()
