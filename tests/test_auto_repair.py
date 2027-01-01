import asyncio
import json
import subprocess
import uuid

import pytest
from fastapi import HTTPException

from backend import auto_repair


@pytest.fixture
def repair_project(tmp_path, monkeypatch):
    project_id = "a1b2c3d4"
    monkeypatch.setattr(auto_repair, "BASE_DIR", tmp_path)
    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / f"sample_{project_id}"
    project_dir.mkdir(parents=True)
    source_file = project_dir / "main.py"
    source_file.write_text("print('before')\n", encoding="utf-8")

    backups_dir = tmp_path / "repair_backups"
    previews_dir = tmp_path / "repair_previews"
    monkeypatch.setattr(auto_repair, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(auto_repair, "BACKUPS_DIR", backups_dir)
    monkeypatch.setattr(auto_repair, "PREVIEWS_DIR", previews_dir)

    def find_project(requested_id):
        if requested_id != project_id:
            raise HTTPException(status_code=404, detail="Project not found.")
        return project_dir.resolve()

    monkeypatch.setattr(auto_repair, "get_project_directory", find_project)
    return {
        "project_id": project_id,
        "project_dir": project_dir,
        "source_file": source_file,
        "backups_dir": backups_dir,
        "previews_dir": previews_dir,
    }


def make_preview(project, repair_id=None):
    repair_id = repair_id or uuid.uuid4().hex
    original = project["source_file"].read_bytes()
    auto_repair.save_preview(
        repair_id,
        {
            "project_id": project["project_id"],
            "project_dir": str(project["project_dir"].resolve()),
            "summary": "Update the sample output.",
            "changes": [
                {
                    "path": "main.py",
                    "content": "print('after')\n",
                    "reason": "Correct the output.",
                    "original_sha256": auto_repair.calculate_hash(original),
                }
            ],
        },
    )
    return repair_id


def test_apply_requires_explicit_approval(repair_project):
    repair_id = make_preview(repair_project)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auto_repair.apply_repair(
                auto_repair.ApplyRepairRequest(
                    repair_id=repair_id,
                    approved=False,
                )
            )
        )

    assert error.value.status_code == 400
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('before')\n"


def test_apply_rejects_stale_preview(repair_project):
    repair_id = make_preview(repair_project)
    repair_project["source_file"].write_text("print('changed elsewhere')\n", encoding="utf-8")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auto_repair.apply_repair(
                auto_repair.ApplyRepairRequest(
                    repair_id=repair_id,
                    approved=True,
                )
            )
        )

    assert error.value.status_code == 409
    assert not (repair_project["backups_dir"] / repair_project["project_id"] / repair_id).exists()


def test_apply_creates_backup_before_verification_unavailable(repair_project):
    repair_id = make_preview(repair_project)

    result = asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
        )
    )

    backup_file = (
        repair_project["backups_dir"]
        / repair_project["project_id"]
        / repair_id
        / "main.py"
    )
    assert backup_file.read_text(encoding="utf-8") == "print('before')\n"
    assert result["verification"]["status"] == "unavailable"
    assert "not run" in result["verification"]["message"]
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('after')\n"


def test_apply_returns_passed_verification(repair_project, monkeypatch):
    (repair_project["project_dir"] / "tests").mkdir()
    (repair_project["project_dir"] / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert True\n",
        encoding="utf-8",
    )
    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setattr(auto_repair.subprocess, "run", fake_run)
    repair_id = make_preview(repair_project)

    result = asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
        )
    )

    assert result["verification"]["status"] == "passed"
    assert result["verification"]["stdout"] == "1 passed"
    assert observed["command"][1:3] == ["-m", "pytest"]
    assert observed["kwargs"]["shell"] is False
    assert observed["kwargs"]["timeout"] == auto_repair.PYTEST_TIMEOUT


def test_apply_returns_failed_verification(repair_project, monkeypatch):
    (repair_project["project_dir"] / "tests").mkdir()
    (repair_project["project_dir"] / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert False\n",
        encoding="utf-8",
    )

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "1 failed", "assert False")

    monkeypatch.setattr(auto_repair.subprocess, "run", fake_run)
    repair_id = make_preview(repair_project)

    result = asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
        )
    )

    assert result["verification"]["status"] == "failed"
    assert "assert False" in result["verification"]["stderr"]
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('after')\n"


def test_verification_is_unavailable_without_existing_tests(repair_project, monkeypatch):
    def should_not_run(*args, **kwargs):
        pytest.fail("pytest must not run when the project has no tests")

    monkeypatch.setattr(auto_repair.subprocess, "run", should_not_run)

    result = auto_repair.run_project_tests(repair_project["project_dir"])

    assert result["status"] == "unavailable"
    assert result["return_code"] is None


def test_failed_verification_can_be_rolled_back(repair_project, monkeypatch):
    (repair_project["project_dir"] / "tests").mkdir()
    (repair_project["project_dir"] / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert False\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        auto_repair.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, "1 failed", "assert False"
        ),
    )
    repair_id = make_preview(repair_project)

    applied = asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
        )
    )
    assert applied["verification"]["status"] == "failed"

    result = asyncio.run(
        auto_repair.rollback_repair(
            auto_repair.RollbackRepairRequest(
                project_id=repair_project["project_id"],
                repair_id=repair_id,
            )
        )
    )

    assert result["status"] == "success"
    assert result["restored_files"] == ["main.py"]
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('before')\n"
    assert (repair_project["backups_dir"] / repair_project["project_id"] / repair_id / "main.py").exists()


def test_rollback_refuses_file_changed_after_repair(repair_project, monkeypatch):
    (repair_project["project_dir"] / "tests").mkdir()
    (repair_project["project_dir"] / "tests" / "test_sample.py").write_text(
        "def test_sample():\n    assert False\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        auto_repair.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, "1 failed", "assert False"
        ),
    )
    repair_id = make_preview(repair_project)
    asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
        )
    )
    repair_project["source_file"].write_text("print('user edit')\n", encoding="utf-8")

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auto_repair.rollback_repair(
                auto_repair.RollbackRepairRequest(
                    project_id=repair_project["project_id"],
                    repair_id=repair_id,
                )
            )
        )

    assert error.value.status_code == 409
    assert "changed after the repair was applied" in error.value.detail
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('user edit')\n"


def test_confirmed_code_review_finding_creates_preview_without_editing_source(
    repair_project, monkeypatch
):
    student_file = repair_project["project_dir"] / "student.py"
    original_student_source = (
        "def make_student(name, age):\n"
        "    return {'name': name, 'age': int(age)}\n"
    )
    student_file.write_text(original_student_source, encoding="utf-8")
    review_findings = (
        "student.py may accept negative or unrealistic ages because age is "
        "converted to int without a range check."
    )

    async def fake_review(request):
        assert request.project_id == repair_project["project_id"]
        return {"status": "success", "review": review_findings}

    generated_content = {
        "summary": "Validate student age before storing the record.",
        "changes": [
            {
                "path": "student.py",
                "content": (
                    "def make_student(name, age):\n"
                    "    age = int(age)\n"
                    "    if age < 0 or age > 120:\n"
                    "        raise ValueError('age must be between 0 and 120')\n"
                    "    return {'name': name, 'age': age}\n"
                ),
                "reason": "The source converts age but does not validate its range.",
                "evidence": "'age': int(age)",
            }
        ],
    }
    observed = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            observed["prompt"] = kwargs["contents"]
            return type("Response", (), {"text": json.dumps(generated_content)})()

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()

    monkeypatch.setattr(auto_repair, "review_project", fake_review)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(auto_repair.genai, "Client", FakeClient)

    result = asyncio.run(
        auto_repair.prepare_bug_fix(
            auto_repair.PrepareBugFixRequest(project_id=repair_project["project_id"])
        )
    )

    assert result["status"] == "preview_ready"
    assert result["files_changed"] == 1
    assert review_findings in observed["prompt"]
    assert "return {'name': name, 'age': int(age)}" in observed["prompt"]
    assert "Treat every review finding as a hypothesis" in observed["prompt"]
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('before')\n"
    assert student_file.read_text(encoding="utf-8") == original_student_source
    preview = auto_repair.load_preview(result["repair_id"])
    assert preview["changes"][0]["path"] == "student.py"
    assert preview["changes"][0]["evidence"] == "'age': int(age)"
    assert "raise ValueError" in preview["changes"][0]["content"]


def test_unconfirmed_review_finding_does_not_create_fake_repair(
    repair_project, monkeypatch
):
    original_source = repair_project["source_file"].read_text(encoding="utf-8")
    review_findings = "main.py may contain an unsupported bug in the output message."

    async def fake_review(request):
        return {"status": "success", "review": review_findings}

    generated_content = {
        "summary": "A bug was found and fixed.",
        "changes": [
            {
                "path": "main.py",
                "content": "print('invented fix')\n",
                "reason": "The source has a problem.",
                "evidence": "raise ValueError('not present')",
            }
        ],
    }

    class FakeModels:
        def generate_content(self, **kwargs):
            return type("Response", (), {"text": json.dumps(generated_content)})()

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()

    monkeypatch.setattr(auto_repair, "review_project", fake_review)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(auto_repair.genai, "Client", FakeClient)

    result = asyncio.run(
        auto_repair.prepare_bug_fix(
            auto_repair.PrepareBugFixRequest(project_id=repair_project["project_id"])
        )
    )

    assert result["files_changed"] == 0
    assert "could be confirmed by direct source inspection" in result["message"]
    assert "could be confirmed by direct source inspection" in result["summary"]
    assert auto_repair.load_preview(result["repair_id"])["changes"] == []
    assert repair_project["source_file"].read_text(encoding="utf-8") == original_source
