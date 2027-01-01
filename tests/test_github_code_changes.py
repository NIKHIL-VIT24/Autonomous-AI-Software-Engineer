import base64
import hashlib
import json
import os
import time

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend import github_auth, github_code_changes as changes
from backend.auth_store import AuthStore
from backend.github_repositories import GitHubAPIResponse

OWNER, REPO, SHA = "101", 501, "b" * 40
ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def code_api(monkeypatch, tmp_path):
    if os.name == "nt":
        monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None))
    store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    monkeypatch.setattr(github_auth, "_frontend_origin", lambda: ORIGIN)
    app = FastAPI()
    app.middleware("http")(changes.no_store_code_changes)
    app.include_router(changes.router)
    return TestClient(app), store


def add_session(store, owner=OWNER, *, expired=False):
    now = int(time.time())
    sid = f"code-session-{owner}"
    store.create_session(session_id=sid, csrf_token=f"csrf-{owner}", github_user_id=owner,
        github_login=f"user-{owner}", access_token="access-super-secret", refresh_token="refresh-super-secret",
        access_expires_at=now + 3600, refresh_expires_at=now + 86400,
        expires_at=now - 1 if expired else now + 7200, now=now)
    return sid


def plan():
    return {
        "schema_version": "1.0", "repository_id": REPO, "repository_name": "octo/sample",
        "issue_number": 17, "issue_title": "Fix login refresh", "analyzed_commit_sha": SHA,
        "issue_analysis": {"problem_summary": "Refresh drops login state.", "main_objective": "Keep the session active.",
            "functional_requirements": [], "expected_behavior": [], "constraints": [], "acceptance_criteria": [],
            "missing_information": [], "ambiguities": []},
        "problem_and_expected_outcome": "Keep login state after refresh.",
        "potentially_affected_files": [{"path": "src/auth.py", "reasoning": "Path suggests authentication code.",
            "evidence": "path and repository structure only; source not inspected"}],
        "implementation_steps": [{"order": 1, "action": "Update the session refresh implementation.", "depends_on": []}],
        "risks_and_edge_cases": [], "suggested_tests": [], "acceptance_criteria": [], "uncertainties_or_questions": [],
    }


def save_approved_plan(store, owner=OWNER, plan_id="a" * 32):
    data = plan()
    store.save_github_issue_plan(owner, plan_id=plan_id, repository_id=REPO, issue_number=17,
        commit_sha=SHA, plan_json=json.dumps(data))
    store.update_github_issue_plan_status(owner, plan_id, "Approved")
    return plan_id


def headers(owner=OWNER):
    return {"Origin": ORIGIN, "X-CSRF-Token": f"csrf-{owner}"}


def test_authentication_required_and_workspace_records_are_owner_scoped(code_api):
    http, store = code_api
    assert http.get("/auth/github/issue-code-changes/" + "c" * 32).status_code == 401
    first, second = add_session(store, "101"), add_session(store, "202")
    plan_id = save_approved_plan(store, "101")
    change_id = "c" * 32
    rel = hashlib.sha256(f"101:{REPO}:{plan_id}:{change_id}".encode("ascii")).hexdigest()
    store.create_github_code_change("101", change_id=change_id, repository_id=REPO, issue_number=17,
        plan_id=plan_id, commit_sha=SHA, workspace_relative_path=rel)
    assert http.get(f"/auth/github/issue-code-changes/{change_id}", cookies={github_auth.SESSION_COOKIE: second}).status_code == 404
    response = http.get(f"/auth/github/issue-code-changes/{change_id}", cookies={github_auth.SESSION_COOKIE: first})
    assert response.status_code == 400  # Owner authorization passes; missing workspace data fails closed.
    assert response.headers["cache-control"] == "no-store"


def test_expired_and_disconnected_sessions_cannot_access_changes(code_api):
    http, store = code_api
    expired = add_session(store, "303", expired=True)
    deleted = add_session(store, "404")
    store.delete_session(deleted)
    for sid in (expired, deleted):
        response = http.get("/auth/github/issue-code-changes/" + "d" * 32,
                            cookies={github_auth.SESSION_COOKIE: sid})
        assert response.status_code == 401


def test_paths_and_generated_schema_reject_untrusted_paths_and_secrets():
    for path in ("../secret.py", "/etc/passwd.py", "C:/x.py", "src\\x.py", "src\nfoo.py", ".env"):
        with pytest.raises(Exception):
            changes._safe_relative_path(path)
    source = [{"path": "src/auth.py", "content": "old", "sha256": hashlib.sha256(b"old").hexdigest()}]
    raw = {"schema_version": "1.0", "changes": [{"path": "../../x.py", "change_type": "modify",
        "original_sha256": source[0]["sha256"], "proposed_content": "new", "explanation": "fix", "plan_step": 1}]}
    with pytest.raises(Exception):
        changes._validate_generated(json.dumps(raw), source, [], plan(), {"title": "Fix login refresh"})

    with pytest.raises(Exception):
        changes._validate_generated("not json", source, [], plan(), {"title": "Fix login refresh"})
    raw["changes"][0]["path"] = "src/auth.py"
    raw["changes"][0]["proposed_content"] = "api_key=abcdefgh12345678"
    with pytest.raises(Exception):
        changes._validate_generated(json.dumps(raw), source, [], plan(), {"title": "Fix login refresh"})


@pytest.mark.anyio
async def test_source_retrieval_pins_commit_and_rejects_binary_or_oversized():
    content = b"print('safe')\n"
    blob_sha = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
    class Client:
        def __init__(self, data): self.data, self.urls = data, []
        async def get(self, url):
            self.urls.append(url)
            return GitHubAPIResponse(200, self.data, {})
    metadata = {"owner_login": "octo", "name": "sample", "full_name": "octo/sample"}
    tree = {"entries": [{"path": "src/auth.py", "type": "blob", "mode": "100644", "size": len(content), "sha": blob_sha}]}
    client = Client({"path": "src/auth.py", "encoding": "base64", "content": base64.b64encode(content).decode(), "sha": blob_sha})
    fetched = await changes._fetch_source_files(client, metadata, SHA, ["src/auth.py"], tree)
    assert fetched[0]["content"] == content.decode()
    assert f"?ref={SHA}" in client.urls[0]
    binary = Client({"path": "src/auth.py", "encoding": "base64", "content": base64.b64encode(b"\x00").decode(), "sha": blob_sha})
    binary_raw = b"\x00"
    binary_sha = hashlib.sha1(b"blob 1\0" + binary_raw).hexdigest()
    binary.data["sha"] = binary_sha
    tree["entries"][0]["sha"] = binary_sha
    with pytest.raises(Exception):
        await changes._fetch_source_files(binary, metadata, SHA, ["src/auth.py"], tree)
    tree["entries"][0]["size"] = changes.MAX_SOURCE_FILE_BYTES + 1
    with pytest.raises(Exception):
        await changes._fetch_source_files(client, metadata, SHA, ["src/auth.py"], tree)


def test_preview_requires_plan_approval_and_separate_code_approval(code_api, monkeypatch):
    http, store = code_api
    sid = add_session(store)
    plan_id = save_approved_plan(store)
    original = "print('old')\n"
    digest = hashlib.sha256(original.encode()).hexdigest()
    metadata = {"id": REPO, "owner_login": "octo", "name": "sample", "full_name": "octo/sample", "default_branch": "main"}
    class FakeClient:
        github_user_id = OWNER
    async def verified(_request, _auth): return FakeClient(), metadata
    async def tree(_client, _metadata, _sha):
        return {"entries": [{"path": "src/auth.py", "type": "blob", "mode": "100644", "size": len(original), "sha": "d" * 40}]}
    async def fetch(*_args): return [{"path": "src/auth.py", "content": original, "sha256": digest}]
    async def issue(*_args): return {"issue_number": 17, "title": "Fix login refresh", "description": "Keep login state."}
    async def overview(*_args, **_kwargs):
        return {"schema_version": "1.0", "repository": {"repository_id": REPO}, "analyzed_commit_sha": SHA,
            "structure": {}, "languages": [], "frameworks": [], "inventory": {}}
    monkeypatch.setattr(changes, "_verified_selection", verified)
    monkeypatch.setattr(changes, "_tree_at_commit", tree)
    monkeypatch.setattr(changes, "_fetch_source_files", fetch)
    monkeypatch.setattr(changes, "_load_issue", issue)
    monkeypatch.setattr(changes, "build_repository_overview", overview)
    monkeypatch.setattr(changes, "serialize_repository_overview", lambda value: value)
    monkeypatch.setattr(changes, "generate_code_response", lambda _prompt: json.dumps({"schema_version": "1.0", "changes": [
        {"path": "src/auth.py", "change_type": "modify", "original_sha256": digest,
         "proposed_content": "print('new')\n", "explanation": "Preserve state", "plan_step": 1}]}))
    cookies = {github_auth.SESSION_COOKIE: sid}
    generated = http.post(f"/auth/github/issue-plans/{plan_id}/code-changes", json={"file_paths": ["src/auth.py"]}, headers=headers(), cookies=cookies)
    assert generated.status_code == 200, generated.text
    change = generated.json()
    assert change["status"] == "Awaiting code approval"
    assert change["changes"][0]["original_content"] == original
    assert change["changes"][0]["proposed_content"] == "print('new')\n"
    assert "access-super-secret" not in generated.text and "refresh-super-secret" not in generated.text
    assert generated.headers["cache-control"] == "no-store"
    not_approved = http.post(f"/auth/github/issue-code-changes/{change['change_id']}/apply", headers=headers(), cookies=cookies)
    assert not_approved.status_code == 409
    approved = http.post(f"/auth/github/issue-code-changes/{change['change_id']}/decision", json={"decision": "approve"}, headers=headers(), cookies=cookies)
    assert approved.status_code == 200 and approved.json()["status"] == "Approved"
    applied = http.post(f"/auth/github/issue-code-changes/{change['change_id']}/apply", headers=headers(), cookies=cookies)
    assert applied.status_code == 200 and applied.json()["status"] == "Applied"
    assert applied.headers["cache-control"] == "no-store"
    workspace_name = hashlib.sha256(f"{OWNER}:{REPO}:{plan_id}:{change['change_id']}".encode("ascii")).hexdigest()
    workspace = store.database_path.parent / "github_issue_workspaces" / workspace_name
    assert (workspace / "workspace/src/auth.py").read_text(encoding="utf-8") == "print('new')\n"
    assert (workspace / "backups/src/auth.py").read_text(encoding="utf-8") == original


def test_hash_mismatch_prevents_application_and_no_overwrite(code_api):
    _http, store = code_api
    root = store.database_path.parent / "workspace"
    root.mkdir()
    directory = root / "change"
    directory.mkdir()
    (directory / "workspace").mkdir()
    target = directory / "workspace" / "auth.py"
    target.write_text("concurrent edit", encoding="utf-8")
    manifest = {"changes": [{"path": "auth.py", "change_type": "modify", "original_sha256": hashlib.sha256(b"original").hexdigest(),
        "proposed_sha256": hashlib.sha256(b"new").hexdigest(), "proposed_content": "new"}]}
    with pytest.raises(Exception):
        changes._apply_changes(directory, manifest)
    assert target.read_text(encoding="utf-8") == "concurrent edit"


def test_partial_application_failure_rolls_back_prior_file(code_api, monkeypatch):
    _http, store = code_api
    root = store.database_path.parent / "rollback-workspace"
    change_dir = root / "change"
    workspace = change_dir / "workspace"
    workspace.mkdir(parents=True)
    original_a, original_b = b"old a", b"old b"
    (workspace / "a.py").write_bytes(original_a)
    (workspace / "b.py").write_bytes(original_b)
    proposed_a, proposed_b = b"new a", b"new b"
    manifest = {"changes": []}
    for path, original, proposed in (("a.py", original_a, proposed_a), ("b.py", original_b, proposed_b)):
        manifest["changes"].append({"path": path, "change_type": "modify",
            "original_sha256": hashlib.sha256(original).hexdigest(),
            "proposed_sha256": hashlib.sha256(proposed).hexdigest(), "proposed_content": proposed.decode()})
    original_write = changes._write_atomic
    calls = {"count": 0}
    def fail_second_apply(path, content):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("mock write failure")
        return original_write(path, content)
    monkeypatch.setattr(changes, "_write_atomic", fail_second_apply)
    with pytest.raises(OSError):
        changes._apply_changes(change_dir, manifest)
    assert (workspace / "a.py").read_bytes() == original_a
    assert (workspace / "b.py").read_bytes() == original_b
    assert (change_dir / "backups/a.py").read_bytes() == original_a
