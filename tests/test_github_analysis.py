import os
import time

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.auth_store import AuthStore
from backend import github_auth, github_analysis as analysis
from backend.github_repositories import GitHubAPIResponse

TOKEN = "analysis-test-token"


@pytest.fixture
def analysis_api(monkeypatch, tmp_path):
    if os.name == "nt":
        monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None))
    store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    app = FastAPI()
    app.middleware("http")(analysis.no_store_repository_analysis)
    app.include_router(analysis.router)
    return TestClient(app), store


def add_session(store, user="101", expired=False):
    now = int(time.time())
    session = f"analysis-session-{user}"
    store.create_session(session_id=session, csrf_token="csrf", github_user_id=user,
        github_login=f"user-{user}", access_token=TOKEN, refresh_token="refresh",
        access_expires_at=now + 3600, refresh_expires_at=now + 86400,
        expires_at=now - 1 if expired else now + 7200, now=now)
    return session


def save_selection(store, user="101", repo_id=123):
    store.save_github_repository_selection(user, repository_id=repo_id,
        repository_name="saved-name", full_repository_name="saved-owner/saved-name",
        owner_login="saved-owner", is_private=True, default_branch="odd/name ?#",
        now=1234567890)


class FakeClient:
    github_user_id = "101"

    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    async def get(self, url):
        self.urls.append(url)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return GitHubAPIResponse(200, value, {})


def github_repo(repo_id=123):
    return {"id": repo_id, "name": "verified", "full_name": "actual/verified",
        "private": True, "description": "verified description", "default_branch": "odd/name ?#",
        "updated_at": "2026-12-01T00:00:00Z", "owner": {"login": "actual"},
        "clone_url": TOKEN, "token": TOKEN}


def patch_client(monkeypatch, client):
    async def from_request(_cls, _request):
        return client
    monkeypatch.setattr(analysis.GitHubAPIClient, "from_request", classmethod(from_request))


def test_metadata_is_verified_allowlisted_owner_scoped_and_no_store(analysis_api, monkeypatch):
    http, store = analysis_api
    session = add_session(store)
    save_selection(store)
    fake = FakeClient([github_repo()])
    patch_client(monkeypatch, fake)
    response = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: session})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["full_name"] == "actual/verified"
    assert "token" not in response.text and TOKEN not in response.text
    assert fake.urls == ["https://api.github.com/repositories/123"]


def test_missing_selection_and_missing_session_fail_without_upstream(analysis_api, monkeypatch):
    http, store = analysis_api
    session = add_session(store)
    fake = FakeClient([])
    patch_client(monkeypatch, fake)
    missing_selection = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: session})
    missing_session = http.get("/auth/github/repository-analysis/metadata")
    assert missing_selection.status_code == 404
    assert missing_session.status_code == 401
    assert fake.urls == []


def test_expired_and_disconnected_sessions_are_rejected(analysis_api, monkeypatch):
    http, store = analysis_api
    expired = add_session(store, "101", expired=True)
    disconnected = add_session(store, "202")
    store.delete_session(disconnected)
    fake = FakeClient([])
    patch_client(monkeypatch, fake)
    expired_response = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: expired})
    disconnected_response = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: disconnected})
    assert expired_response.status_code == disconnected_response.status_code == 401
    assert expired_response.headers["cache-control"] == disconnected_response.headers["cache-control"] == "no-store"
    assert fake.urls == []


def test_two_users_do_not_share_selection(analysis_api, monkeypatch):
    http, store = analysis_api
    first = add_session(store, "101")
    second = add_session(store, "202")
    save_selection(store, "202", 222)
    fake = FakeClient([github_repo(222)])
    fake.github_user_id = "202"
    patch_client(monkeypatch, fake)
    response = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: second})
    assert response.status_code == 200
    assert fake.urls == ["https://api.github.com/repositories/222"]
    assert store.get_github_repository_selection("101") is None


def test_structure_resolves_quoted_branch_and_returns_inventory_only(analysis_api, monkeypatch):
    http, store = analysis_api
    session = add_session(store)
    save_selection(store)
    fake = FakeClient([github_repo(), {"commit": {"sha": "a" * 40}},
        {"truncated": False, "tree": [
            {"path": "src/main.py", "type": "blob", "size": 42},
            {"path": "src", "type": "tree"},
        ]}])
    patch_client(monkeypatch, fake)
    response = http.get("/auth/github/repository-analysis/structure", cookies={github_auth.SESSION_COOKIE: session})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["commit_sha"] == "a" * 40
    assert body["counts"] == {"files": 1, "directories": 1, "submodules": 0}
    assert body["entries"][0] == {"path": "src/main.py", "type": "blob", "size": 42}
    assert "%2F" in fake.urls[1] and "%3F" in fake.urls[1] and "%23" in fake.urls[1]
    assert "contents" not in response.text and TOKEN not in response.text


@pytest.mark.parametrize("path", ["../secret", "/absolute", "C:/secret", "a\\b", "a/./b", "a//b", "bad\nname"])
def test_structure_rejects_unsafe_paths(analysis_api, monkeypatch, path):
    http, store = analysis_api
    session = add_session(store)
    save_selection(store)
    fake = FakeClient([github_repo(), {"commit": {"sha": "b" * 40}},
        {"truncated": False, "tree": [{"path": path, "type": "blob", "size": 1}]}])
    patch_client(monkeypatch, fake)
    response = http.get("/auth/github/repository-analysis/structure", cookies={github_auth.SESSION_COOKIE: session})
    assert response.status_code == 502
    assert response.headers["cache-control"] == "no-store"


def test_structure_rejects_truncated_tree_and_repository_id_mismatch(analysis_api, monkeypatch):
    http, store = analysis_api
    session = add_session(store)
    save_selection(store)
    fake = FakeClient([github_repo(), {"commit": {"sha": "c" * 40}}, {"truncated": True, "tree": []}])
    patch_client(monkeypatch, fake)
    truncated = http.get("/auth/github/repository-analysis/structure", cookies={github_auth.SESSION_COOKIE: session})
    assert truncated.status_code == 413 and "truncated" in truncated.text
    patch_client(monkeypatch, FakeClient([github_repo(999)]))
    mismatch = http.get("/auth/github/repository-analysis/metadata", cookies={github_auth.SESSION_COOKIE: session})
    assert mismatch.status_code == 502


@pytest.mark.parametrize("limit", ["entries", "inventory"])
def test_structure_enforces_inventory_bounds(analysis_api, monkeypatch, limit):
    http, store = analysis_api
    session = add_session(store)
    save_selection(store)
    if limit == "entries":
        monkeypatch.setattr(analysis, "MAX_TREE_ENTRIES", 1)
    else:
        monkeypatch.setattr(analysis, "MAX_INVENTORY_BYTES", 1)
    fake = FakeClient([github_repo(), {"commit": {"sha": "d" * 40}},
        {"truncated": False, "tree": [
            {"path": "file.txt", "type": "blob", "size": 1},
            {"path": "docs/readme.md", "type": "blob", "size": 2},
        ]}])
    patch_client(monkeypatch, fake)
    response = http.get("/auth/github/repository-analysis/structure", cookies={github_auth.SESSION_COOKIE: session})
    assert response.status_code == 413
    assert response.headers["cache-control"] == "no-store"
