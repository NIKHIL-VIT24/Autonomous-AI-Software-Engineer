"""P3 tests: fencing lock, code-change listing/rollback, branches, commit/push & PRs."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend import (
    github_auth,
    github_code_changes,
    github_repositories,
    github_workflows,
    main,
)
from backend.auth_store import AuthStore
from backend.github_auth import AuthenticatedGitHubSession
from backend.github_repositories import GitHubAPIClient, GitHubAPIError, GitHubAPIResponse


@pytest.fixture
def p3_store(tmp_path, monkeypatch):
    monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *a, **kw: None))
    store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(github_auth, "_store", lambda: store)

    async def allow_csrf(_request, _auth):
        return None

    monkeypatch.setattr(github_repositories, "_require_selection_origin_and_csrf", allow_csrf)
    monkeypatch.setattr(github_workflows, "_require_selection_origin_and_csrf", allow_csrf)
    return store


def _seed_applied_change(store, user_id="101", repo_id=55, issue_number=12, file_path="src/app.py",
                         orig="x = 1\n", prop="x = 2\n", change_id="c" * 32, plan_id="d" * 32):
    sha = "a" * 40
    plan = {
        "schema_version": "1.0", "repository_id": repo_id, "repository_name": "octo/demo",
        "issue_number": issue_number, "issue_title": "Update x", "analyzed_commit_sha": sha,
        "issue_analysis": {
            "problem_summary": "p", "main_objective": "o", "functional_requirements": [],
            "expected_behavior": [], "constraints": [], "acceptance_criteria": [],
            "missing_information": [], "ambiguities": [],
        },
        "problem_and_expected_outcome": "Update x",
        "potentially_affected_files": [{"path": file_path, "reasoning": "r",
                                        "evidence": "path and repository structure only; source not inspected"}],
        "implementation_steps": [{"order": 1, "action": "Edit file", "depends_on": []}],
        "risks_and_edge_cases": [], "suggested_tests": [], "acceptance_criteria": [],
        "uncertainties_or_questions": [],
    }
    store.save_github_issue_plan(user_id, plan_id=plan_id, repository_id=repo_id,
                                 issue_number=issue_number, commit_sha=sha, plan_json=json.dumps(plan))
    store.update_github_issue_plan_status(user_id, plan_id, "Approved")
    rel = hashlib.sha256(f"{user_id}:{repo_id}:{plan_id}:{change_id}".encode("ascii")).hexdigest()
    record = store.create_github_code_change(user_id, change_id=change_id, repository_id=repo_id,
                                             issue_number=issue_number, plan_id=plan_id,
                                             commit_sha=sha, workspace_relative_path=rel)
    store.transition_github_code_change(user_id, change_id, "approve")
    store.transition_github_code_change(user_id, change_id, "begin_apply")
    store.transition_github_code_change(user_id, change_id, "applied")

    _root, directory = github_code_changes._change_directory(store, record)
    ws = directory / "workspace" / file_path
    bk = directory / "backups" / file_path
    ws.parent.mkdir(parents=True, exist_ok=True)
    bk.parent.mkdir(parents=True, exist_ok=True)
    ws.write_bytes(prop.encode("utf-8"))
    bk.write_bytes(orig.encode("utf-8"))

    manifest = {
        "change_id": change_id, "repository_id": repo_id, "issue_number": issue_number,
        "plan_id": plan_id, "analyzed_commit_sha": sha, "status": "Applied", "workspace_id": change_id,
        "changes": [{
            "path": file_path, "change_type": "modify",
            "original_content": orig, "original_sha256": hashlib.sha256(orig.encode()).hexdigest(),
            "proposed_content": prop, "proposed_sha256": hashlib.sha256(prop.encode()).hexdigest(),
            "explanation": "Update x value", "plan_step": 1,
        }],
    }
    github_code_changes._save_manifest(directory, manifest)
    return record, directory, ws


def _override_user(user_id="101", login="alice"):
    main.app.dependency_overrides[github_auth.require_github_session] = (
        lambda: AuthenticatedGitHubSession(github_user_id=user_id, github_login=login)
    )


def test_fencing_lock_expiry_stale_owner_and_invalid_release(p3_store):
    first = p3_store.acquire_auth_operation(now=100, lease_seconds=10)
    assert first is not None
    assert p3_store.is_auth_operation_owner(first, now=105)
    assert not p3_store.is_auth_operation_owner(first, now=110)

    # Expired lock can be acquired by a new owner with a higher fencing token.
    second = p3_store.acquire_auth_operation(now=110, lease_seconds=10)
    assert second is not None and second != first
    assert int(second.split(":")[0]) > int(first.split(":")[0])

    # Stale owner cannot release or invalidate the newer holder's lock.
    assert p3_store.release_auth_operation(first) is False
    assert p3_store.release_auth_operation(None) is False
    assert p3_store.is_auth_operation_owner(second, now=115)

    # Valid owner releases cleanly.
    assert p3_store.release_auth_operation(second) is True
    assert not p3_store.is_auth_operation_owner(second, now=115)


def test_list_code_changes_is_owner_scoped_and_omits_internal_paths(p3_store):
    _seed_applied_change(p3_store, user_id="101", change_id="1" * 32, plan_id="2" * 32)
    _seed_applied_change(p3_store, user_id="202", change_id="3" * 32, plan_id="4" * 32)

    _override_user("101", "alice")
    try:
        client = TestClient(main.app)
        resp = client.get("/auth/github/issue-code-changes")
    finally:
        main.app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["code_changes"][0]["change_id"] == "1" * 32
    assert "workspace_relative_path" not in body["code_changes"][0]


def test_manual_rollback_requires_confirmation_verifies_hash_and_restores(p3_store):
    _record, _dir, ws = _seed_applied_change(p3_store, user_id="101", change_id="5" * 32, plan_id="6" * 32)

    _override_user("101", "alice")
    try:
        client = TestClient(main.app)
        # Missing explicit confirmation rejected
        assert client.post(f"/auth/github/issue-code-changes/{'5' * 32}/rollback", json={"confirmed": False}).status_code == 400
        # Hash mismatch refuses to overwrite newer edits
        ws.write_text("external edit\n", encoding="utf-8")
        conflict = client.post(f"/auth/github/issue-code-changes/{'5' * 32}/rollback", json={"confirmed": True})
        assert conflict.status_code == 409
        assert ws.read_text(encoding="utf-8") == "external edit\n"

        # Restore expected hash and succeed
        ws.write_bytes(b"x = 2\n")
        ok = client.post(f"/auth/github/issue-code-changes/{'5' * 32}/rollback", json={"confirmed": True})
        assert ok.status_code == 200
        assert ok.json()["rollback_status"] == "rolled_back"
        assert ws.read_text(encoding="utf-8") == "x = 1\n"

        # Second rollback rejected
        assert client.post(f"/auth/github/issue-code-changes/{'5' * 32}/rollback", json={"confirmed": True}).status_code == 409
    finally:
        main.app.dependency_overrides.clear()


def test_branch_validation_default_protection_and_duplicate_conflict(p3_store, monkeypatch):
    meta = {"id": 55, "owner_login": "octo", "name": "demo", "full_name": "octo/demo", "default_branch": "main"}

    class FakeClient:
        async def get(self, url):
            if url.endswith("/git/ref/heads/existing-branch"):
                return GitHubAPIResponse(200, {"object": {"sha": "b" * 40}}, {})
            if url.endswith("/git/ref/heads/main"):
                return GitHubAPIResponse(200, {"object": {"sha": "a" * 40}}, {})
            raise GitHubAPIError("not_found", status_code=404)

        async def request_json(self, method, url, payload=None):
            assert method == "POST"
            assert payload["ref"] == "refs/heads/feat/new-fix"
            return GitHubAPIResponse(201, {"ref": payload["ref"]}, {})

    async def fake_selection(_req, _auth):
        return FakeClient(), meta

    monkeypatch.setattr(github_workflows, "_verified_selection", fake_selection)
    _override_user("101", "alice")
    try:
        client = TestClient(main.app)
        assert client.post("/auth/github/branches", json={"branch_name": "bad branch name", "base_branch": "main"}).status_code == 422
        assert client.post("/auth/github/branches", json={"branch_name": "main", "base_branch": "main"}).status_code == 400
        assert client.post("/auth/github/branches", json={"branch_name": "existing-branch", "base_branch": "main"}).status_code == 409
        created = client.post("/auth/github/branches", json={"branch_name": "feat/new-fix", "base_branch": "main"})
        assert created.status_code == 200
        assert created.json()["status"] == "created"
    finally:
        main.app.dependency_overrides.clear()


def test_commit_push_enforces_approval_non_default_branch_no_force_and_pr_no_duplicate(p3_store, monkeypatch):
    change_id = "7" * 32
    _seed_applied_change(p3_store, user_id="101", change_id=change_id, plan_id="8" * 32)
    meta = {"id": 55, "owner_login": "octo", "name": "demo", "full_name": "octo/demo", "default_branch": "main"}
    recorded = {"patch_force": None, "open_prs": []}

    class FakeClient:
        async def get(self, url):
            if "/git/ref/heads/" in url:
                return GitHubAPIResponse(200, {"object": {"sha": "a" * 40}}, {})
            if "/git/commits/" in url:
                return GitHubAPIResponse(200, {"tree": {"sha": "b" * 40}}, {})
            if "/pulls?state=open" in url:
                return GitHubAPIResponse(200, recorded["open_prs"], {})
            if url.endswith("/pulls/42"):
                return GitHubAPIResponse(
                    200,
                    {"number": 42, "title": "Fix", "state": "open", "html_url": "https://github.com/octo/demo/pull/42",
                     "head": {"ref": "feat/fix"}, "base": {"ref": "main"}, "draft": False},
                    {},
                )
            raise AssertionError(f"Unexpected GET {url}")

        async def request_json(self, method, url, payload=None):
            if url.endswith("/git/blobs"):
                return GitHubAPIResponse(201, {"sha": "1" * 40}, {})
            if url.endswith("/git/trees"):
                return GitHubAPIResponse(201, {"sha": "2" * 40}, {})
            if url.endswith("/git/commits"):
                return GitHubAPIResponse(201, {"sha": "3" * 40}, {})
            if method == "PATCH" and "/git/refs/heads/" in url:
                recorded["patch_force"] = payload["force"]
                return GitHubAPIResponse(200, {"object": {"sha": payload["sha"]}}, {})
            if url.endswith("/pulls"):
                pr = {"number": 42, "title": payload["title"], "state": "open",
                      "html_url": "https://github.com/octo/demo/pull/42"}
                recorded["open_prs"].append(pr)
                return GitHubAPIResponse(201, pr, {})
            raise AssertionError(f"Unexpected {method} {url}")

    async def fake_selection(_req, _auth):
        return FakeClient(), meta

    monkeypatch.setattr(github_workflows, "_verified_selection", fake_selection)
    _override_user("101", "alice")
    try:
        client = TestClient(main.app)
        # Missing approval blocked
        assert client.post(
            f"/auth/github/issue-code-changes/{change_id}/commit-push",
            json={"branch_name": "feat/fix", "base_branch": "main", "approved": False},
        ).status_code == 400
        # Default branch blocked
        assert client.post(
            f"/auth/github/issue-code-changes/{change_id}/commit-push",
            json={"branch_name": "main", "base_branch": "main", "approved": True},
        ).status_code == 400
        # Commit & push succeeds with force=False
        pushed = client.post(
            f"/auth/github/issue-code-changes/{change_id}/commit-push",
            json={"branch_name": "feat/fix", "base_branch": "main", "approved": True},
        )
        assert pushed.status_code == 200
        assert pushed.json()["status"] == "committed_and_pushed"
        assert recorded["patch_force"] is False

        # PR requires explicit confirmation
        assert client.post(
            "/auth/github/pull-requests",
            json={"change_id": change_id, "branch_name": "feat/fix", "base_branch": "main", "confirmed": False},
        ).status_code == 400
        # First PR succeeds
        pr = client.post(
            "/auth/github/pull-requests",
            json={"change_id": change_id, "branch_name": "feat/fix", "base_branch": "main", "confirmed": True},
        )
        assert pr.status_code == 200
        assert pr.json()["pr_number"] == 42
        # Duplicate PR rejected
        dup = client.post(
            "/auth/github/pull-requests",
            json={"change_id": change_id, "branch_name": "feat/fix", "base_branch": "main", "confirmed": True},
        )
        assert dup.status_code == 409
        # Live status inspection explicitly reports auto_merge_disabled=True
        live = client.get("/auth/github/pull-requests/42")
        assert live.status_code == 200
        assert live.json()["auto_merge_disabled"] is True
    finally:
        main.app.dependency_overrides.clear()


def test_commit_push_blocks_secrets_in_workspace_file(p3_store, monkeypatch):
    change_id = "9" * 32
    _seed_applied_change(
        p3_store, user_id="101", change_id=change_id, plan_id="0" * 32,
        prop='token = "ghp_1234567890abcdefghij12345"\n',
    )
    meta = {"id": 55, "owner_login": "octo", "name": "demo", "full_name": "octo/demo", "default_branch": "main"}

    async def fake_selection(_req, _auth):
        return SimpleNamespace(), meta

    monkeypatch.setattr(github_workflows, "_verified_selection", fake_selection)
    _override_user("101", "alice")
    try:
        client = TestClient(main.app)
        resp = client.post(
            f"/auth/github/issue-code-changes/{change_id}/commit-push",
            json={"branch_name": "feat/leak", "base_branch": "main", "approved": True},
        )
        assert resp.status_code == 422
        assert "secret" in resp.json()["detail"].lower()
    finally:
        main.app.dependency_overrides.clear()


def test_auto_merge_is_strictly_blocked_at_client_and_openapi_level():
    client = GitHubAPIClient("tok", github_user_id="1", github_login="alice")
    import asyncio
    with pytest.raises(GitHubAPIError) as err:
        asyncio.run(client.request_json("PATCH", "https://api.github.com/repos/octo/demo/pulls/12/merge", {}))
    assert err.value.code == "forbidden"

    paths = list(main.app.openapi()["paths"].keys())
    assert not any("/merge" in path for path in paths)
