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

    def fake_generate(**kwargs):
        observed["prompt"] = kwargs["contents"]
        return type("Response", (), {"text": json.dumps(generated_content)})()

    monkeypatch.setattr(auto_repair, "review_project", fake_review)
    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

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

    def fake_generate(**kwargs):
        return type("Response", (), {"text": json.dumps(generated_content)})()

    monkeypatch.setattr(auto_repair, "review_project", fake_review)
    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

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


def test_prepare_repair_normal_source_file_succeeds_and_excludes_tests(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def test_ok():\n    assert True\n"
    test_file.write_text(original_test, encoding="utf-8")
    observed = {}

    def fake_generate(**kwargs):
        observed["prompt"] = kwargs["contents"]
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Fix runtime print statement.",
                        "changes": [
                            {
                                "path": "main.py",
                                "content": "print('fixed')\n",
                                "reason": "Fix output.",
                                "evidence": "print('before')",
                            }
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(
                project_id=repair_project["project_id"],
                return_code=1,
                stderr="AssertionError: expected fixed",
            )
        )
    )

    assert result["status"] == "preview_ready"
    assert result["ai_called"] is True
    assert result["files_changed"] == 1
    assert result["changes"][0]["path"] == "main.py"
    assert result["rejected_changes"] == []
    assert "--- FILE: main.py ---" in observed["prompt"]
    assert "--- FILE: test_sms.py" not in observed["prompt"]
    assert test_file.read_text(encoding="utf-8") == original_test
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('before')\n"


def test_prepare_repair_rejects_existing_test_file_with_structured_422(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def test_ok():\n    assert True\n"
    test_file.write_text(original_test, encoding="utf-8")

    def fake_generate(**kwargs):
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Unexpected edit to protected test file.",
                        "changes": [
                            {
                                "path": "test_sms.py",
                                "content": "def test_fixed():\n    assert True\n",
                                "reason": "Edit test directly.",
                            }
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            auto_repair.prepare_repair(
                auto_repair.PrepareRepairRequest(
                    project_id=repair_project["project_id"],
                    return_code=1,
                    stderr="AssertionError: expected True in test_sms.py",
                )
            )
        )

    assert exc_info.value.status_code == 422
    detail = exc_info.value.detail
    assert isinstance(detail, dict)
    assert detail["code"] == "protected_test_file_rejected"
    assert "test_sms.py" in detail["message"]
    assert detail["rejected_changes"] == [
        {
            "path": "test_sms.py",
            "reason": "AI repairs cannot modify existing test files.",
        }
    ]
    assert test_file.read_text(encoding="utf-8") == original_test
    assert not repair_project["previews_dir"].exists() or list(repair_project["previews_dir"].iterdir()) == []


def test_prepare_repair_protected_test_syntax_error_skips_ai(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def:\n    pass\n"
    test_file.write_text(original_test, encoding="utf-8")

    def should_not_call_ai(**kwargs):
        pytest.fail("Gemini must not be called when only protected test files have errors")

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", should_not_call_ai)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(
                project_id=repair_project["project_id"],
                return_code=1,
                stderr="SyntaxError: invalid syntax in test_sms.py line 1",
            )
        )
    )

    assert result["status"] == "no_eligible_repair_targets"
    assert result["ai_called"] is False
    assert result["repair_id"] is None
    assert result["files_changed"] == 0
    assert result["changes"] == []
    assert result["application_issues"] == []
    assert len(result["protected_test_issues"]) == 1
    assert result["protected_test_issues"][0]["path"] == "test_sms.py"
    assert result["protected_test_issues"][0]["error_type"] == "syntax_error"
    assert result["protected_test_issues"][0]["line"] == 1
    assert "test_sms.py" in result["message"]
    assert "test_sms.py" in result["summary"]
    assert test_file.read_text(encoding="utf-8") == original_test
    assert not repair_project["previews_dir"].exists() or list(repair_project["previews_dir"].iterdir()) == []


def test_prepare_repair_mixed_app_and_test_findings_only_sends_app_files_to_ai(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def:\n    pass\n"
    test_file.write_text(original_test, encoding="utf-8")
    observed = {}

    def fake_generate(**kwargs):
        observed["prompt"] = kwargs["contents"]
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Fix main.py runtime error.",
                        "changes": [
                            {
                                "path": "main.py",
                                "content": "print('fixed')\n",
                                "reason": "Fix main.py issue.",
                            }
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(
                project_id=repair_project["project_id"],
                return_code=1,
                stderr="Error in main.py and SyntaxError in test_sms.py",
            )
        )
    )

    assert "--- FILE: main.py ---" in observed["prompt"]
    assert "--- FILE: test_sms.py ---" not in observed["prompt"]
    assert "EXCLUDED PROTECTED TEST-FILE ISSUES" in observed["prompt"]
    assert "test_sms.py" in observed["prompt"]

    assert result["status"] == "preview_ready"
    assert result["ai_called"] is True
    assert result["files_changed"] == 1
    assert [c["path"] for c in result["changes"]] == ["main.py"]
    assert [i["path"] for i in result["application_issues"]] == ["main.py"]
    assert [i["path"] for i in result["protected_test_issues"]] == ["test_sms.py"]
    assert "test_sms.py" in result["message"]
    assert test_file.read_text(encoding="utf-8") == original_test


def test_prepare_repair_project_with_only_test_files_returns_no_eligible_targets(
    tmp_path, monkeypatch
):
    project_id = "deadbeef"
    monkeypatch.setattr(auto_repair, "BASE_DIR", tmp_path)
    projects_root = tmp_path / "generated_projects"
    project_dir = projects_root / f"only_tests_{project_id}"
    tests_dir = project_dir / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_only.py").write_text("def test_one():\n    assert False\n", encoding="utf-8")
    monkeypatch.setattr(auto_repair, "PROJECTS_DIR", projects_root)
    monkeypatch.setattr(auto_repair, "PREVIEWS_DIR", tmp_path / "repair_previews")
    monkeypatch.setattr(auto_repair, "get_project_directory", lambda pid: project_dir.resolve())

    def should_not_call_ai(**kwargs):
        pytest.fail("Gemini must not be called when no editable source files exist")

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", should_not_call_ai)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(project_id=project_id, return_code=1)
        )
    )

    assert result["status"] == "no_eligible_repair_targets"
    assert result["ai_called"] is False
    assert result["files_changed"] == 0
    assert result["changes"] == []


def test_prepare_bug_fix_protected_test_syntax_error_skips_ai(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    test_file.write_text("def:\n    pass\n", encoding="utf-8")

    async def fake_review(request):
        return {"status": "success", "review": "test_sms.py has a syntax error on line 1."}

    def should_not_call_ai(**kwargs):
        pytest.fail("Gemini repair must not be called when only protected test files have issues")

    monkeypatch.setattr(auto_repair, "review_project", fake_review)
    monkeypatch.setattr(auto_repair.ai_client, "generate_content", should_not_call_ai)

    result = asyncio.run(
        auto_repair.prepare_bug_fix(
            auto_repair.PrepareBugFixRequest(project_id=repair_project["project_id"])
        )
    )

    assert result["status"] == "no_eligible_repair_targets"
    assert result["ai_called"] is False
    assert result["protected_test_issues"][0]["path"] == "test_sms.py"


@pytest.mark.parametrize(
    "path,expected",
    [
        ("test_sms.py", True),
        ("tests/test_app.py", True),
        ("tests/helpers.py", True),
        ("pkg/Tests/sample.py", True),
        ("frontend/__tests__/App.jsx", True),
        ("conftest.py", True),
        ("src/conftest.py", True),
        ("sms_test.py", True),
        ("src/app.test.js", True),
        ("src/app.spec.tsx", True),
        ("test_app.js", True),
        ("main.py", False),
        ("sms.py", False),
        ("models.py", False),
        ("contest.py", False),
        ("latest_utils.py", False),
        ("testing_helpers.py", False),
        ("tests_manager.py", False),
        ("test_data.json", False),
        ("test_notes.md", False),
        ("test_input.txt", False),
        ("my_tests/main.py", False),
    ],
)
def test_is_protected_test_path_classification(path, expected):
    assert auto_repair.is_protected_test_path(path) is expected


def test_prepare_repair_allows_non_code_test_prefix_resource_file(
    repair_project, monkeypatch
):
    data_file = repair_project["project_dir"] / "test_data.json"
    data_file.write_text('{"valid": false}\n', encoding="utf-8")

    def fake_generate(**kwargs):
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Fix sample JSON fixture.",
                        "changes": [
                            {
                                "path": "test_data.json",
                                "content": '{"valid": true}\n',
                                "reason": "Fix invalid flag value.",
                            }
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(
                project_id=repair_project["project_id"],
                return_code=1,
            )
        )
    )

    assert result["status"] == "preview_ready"
    assert result["files_changed"] == 1
    assert result["changes"][0]["path"] == "test_data.json"
    assert result["rejected_changes"] == []


def test_prepare_repair_mixed_proposal_keeps_source_and_rejects_test_file(
    repair_project, monkeypatch
):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def test_ok():\n    assert True\n"
    test_file.write_text(original_test, encoding="utf-8")

    def fake_generate(**kwargs):
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Fix main.py and test_sms.py.",
                        "changes": [
                            {
                                "path": "main.py",
                                "content": "print('fixed')\n",
                                "reason": "Fix runtime bug.",
                            },
                            {
                                "path": "test_sms.py",
                                "content": "def test_fixed():\n    assert True\n",
                                "reason": "Fix test assertion.",
                            },
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    result = asyncio.run(
        auto_repair.prepare_repair(
            auto_repair.PrepareRepairRequest(
                project_id=repair_project["project_id"],
                return_code=1,
                stderr="AssertionError: expected fixed in main.py",
            )
        )
    )

    assert result["status"] == "preview_ready"
    assert result["files_changed"] == 1
    assert [c["path"] for c in result["changes"]] == ["main.py"]
    assert [r["path"] for r in result["rejected_changes"]] == ["test_sms.py"]
    assert "test_sms.py" in result["message"]

    preview = auto_repair.load_preview(result["repair_id"])
    assert [c["path"] for c in preview["changes"]] == ["main.py"]
    assert [r["path"] for r in preview["rejected_changes"]] == ["test_sms.py"]

    applied = asyncio.run(
        auto_repair.apply_repair(
            auto_repair.ApplyRepairRequest(
                repair_id=result["repair_id"],
                approved=True,
            )
        )
    )
    assert applied["files_modified"] == ["main.py"]
    assert repair_project["source_file"].read_text(encoding="utf-8") == "print('fixed')\n"
    assert test_file.read_text(encoding="utf-8") == original_test


@pytest.mark.parametrize(
    "bad_path",
    [
        "../tests/test_sms.py",
        "../outside.py",
        ".env",
        "/etc/passwd",
        "missing_file.py",
    ],
)
def test_prepare_repair_rejects_invalid_and_traversal_paths_with_422(
    repair_project, monkeypatch, bad_path
):
    def fake_generate(**kwargs):
        return type(
            "Response",
            (),
            {
                "text": json.dumps(
                    {
                        "summary": "Attempt unsafe write.",
                        "changes": [
                            {
                                "path": bad_path,
                                "content": "print('evil')\n",
                                "reason": "Unsafe target.",
                            }
                        ],
                    }
                )
            },
        )()

    monkeypatch.setattr(auto_repair.ai_client, "generate_content", fake_generate)

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            auto_repair.prepare_repair(
                auto_repair.PrepareRepairRequest(
                    project_id=repair_project["project_id"],
                    return_code=1,
                )
            )
        )

    assert exc_info.value.status_code == 422
    assert isinstance(exc_info.value.detail, dict)
    assert exc_info.value.detail["code"] == "invalid_repair_path"


def test_apply_repair_blocks_crafted_preview_targeting_test_file(repair_project):
    test_file = repair_project["project_dir"] / "test_sms.py"
    original_test = "def test_keep():\n    assert True\n"
    test_file.write_text(original_test, encoding="utf-8")

    repair_id = uuid.uuid4().hex
    auto_repair.save_preview(
        repair_id,
        {
            "project_id": repair_project["project_id"],
            "project_dir": str(repair_project["project_dir"].resolve()),
            "summary": "Tampered preview",
            "changes": [
                {
                    "path": "test_sms.py",
                    "content": "def test_keep():\n    assert False\n",
                    "reason": "Tampered test edit.",
                    "original_sha256": auto_repair.calculate_hash(test_file.read_bytes()),
                }
            ],
        },
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            auto_repair.apply_repair(
                auto_repair.ApplyRepairRequest(repair_id=repair_id, approved=True)
            )
        )

    assert exc_info.value.status_code == 403
    assert "cannot modify existing test files" in exc_info.value.detail
    assert test_file.read_text(encoding="utf-8") == original_test
