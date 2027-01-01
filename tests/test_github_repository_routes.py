import io
import json
import os
import time
import urllib.error
from email.message import Message

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.auth_store import AuthStore, AuthStoreError
from backend import github_auth
from backend import github_repositories as repositories


API_TOKEN = "route-test-access-token-must-not-leak"
REFRESH_TOKEN = "route-test-refresh-token-must-not-leak"
ORIGIN = "http://127.0.0.1:5173"
SESSION_COOKIE = github_auth.SESSION_COOKIE


class FakeResponse:
    def __init__(self, data, *, status=200, headers=None):
        self.status = status
        self.headers = headers or {}
        self.body = data

    def read(self, size=-1):
        if size < 0:
            body, self.body = self.body, b""
            return body
        body, self.body = self.body[:size], self.body[size:]
        return body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def github_repository(repository_id=7001, **overrides):
    value = {
        "id": repository_id,
        "name": "server-name",
        "full_name": "github-owner/server-name",
        "private": True,
        "description": "Only this description must not be stored.",
        "default_branch": "main",
        "updated_at": "2026-12-08T12:00:00Z",
        "owner": {"login": "github-owner", "id": 900},
        "clone_url": "https://github.com/github-owner/server-name.git",
        "access_token": API_TOKEN,
        "refresh_token": REFRESH_TOKEN,
    }
    value.update(overrides)
    return value


@pytest.fixture
def selection_api(monkeypatch, tmp_path):
    if os.name == "nt":
        monkeypatch.setattr(
            AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None)
        )
    store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    monkeypatch.setattr(github_auth, "_frontend_origin", lambda: ORIGIN)
    app = FastAPI()
    app.middleware("http")(repositories.no_store_repository_selection)
    app.include_router(repositories.router)
    return TestClient(app), store


def add_session(store, *, user_id="101", session_id=None, expired=False):
    now = int(time.time())
    session_id = session_id or f"session-{user_id}"
    csrf = f"csrf-{user_id}"
    store.create_session(
        session_id=session_id,
        csrf_token=csrf,
        github_user_id=user_id,
        github_login=f"login-{user_id}",
        access_token=API_TOKEN,
        refresh_token=REFRESH_TOKEN,
        access_expires_at=now + 3600,
        refresh_expires_at=now + 86400,
        expires_at=now - 1 if expired else now + 7200,
        now=now,
    )
    return session_id, csrf


def request_headers(csrf, **extra):
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf, **extra}


def test_missing_expired_and_disconnected_sessions_are_rejected(selection_api, monkeypatch):
    client, store = selection_api
    calls = []
    monkeypatch.setattr(
        repositories, "_open_url", lambda *_args, **_kwargs: calls.append(True)
    )

    missing = client.put(
        "/auth/github/selected-repository",
        json={"repository_id": 7001},
        headers=request_headers("csrf-101"),
    )
    expired_id, expired_csrf = add_session(store, user_id="102", expired=True)
    expired = client.put(
        "/auth/github/selected-repository",
        json={"repository_id": 7001},
        headers=request_headers(expired_csrf),
        cookies={SESSION_COOKIE: expired_id},
    )
    disconnected_id, disconnected_csrf = add_session(store, user_id="103")
    store.delete_session(disconnected_id)
    disconnected = client.get(
        "/auth/github/selected-repository",
        headers=request_headers(disconnected_csrf),
        cookies={SESSION_COOKIE: disconnected_id},
    )

    assert [missing.status_code, expired.status_code, disconnected.status_code] == [401] * 3
    assert all(response.headers["cache-control"] == "no-store" for response in (missing, expired, disconnected))
    assert calls == []


@pytest.mark.parametrize("value", [True, 0, -1, 1.5, "7001", None])
def test_put_rejects_non_numeric_or_invalid_repository_ids(selection_api, value, monkeypatch):
    client, store = selection_api
    session_id, csrf = add_session(store)
    calls = []
    monkeypatch.setattr(
        repositories, "_open_url", lambda *_args, **_kwargs: calls.append(True)
    )

    response = client.put(
        "/auth/github/selected-repository",
        json={"repository_id": value},
        headers=request_headers(csrf),
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert calls == []


def test_put_verifies_repository_and_persists_only_server_metadata(selection_api, monkeypatch):
    client, store = selection_api
    session_id, csrf = add_session(store)
    calls = []

    def fake_open(request, *, timeout):
        calls.append(request)
        return FakeResponse(json.dumps(github_repository()).encode())

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = client.put(
        "/auth/github/selected-repository",
        json={
            "repository_id": 7001,
            "owner_login": "attacker",
            "repository_name": "forged",
            "github_user_id": "202",
            "owner_id": "202",
        },
        headers=request_headers(csrf),
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body == {
        "repository_id": 7001,
        "repository_name": "server-name",
        "full_repository_name": "github-owner/server-name",
        "owner_login": "github-owner",
        "is_private": True,
        "default_branch": "main",
        "updated_at": body["updated_at"],
    }
    assert API_TOKEN not in response.text
    assert REFRESH_TOKEN not in response.text
    assert "clone_url" not in response.text
    assert calls[0].full_url == "https://api.github.com/repositories/7001"
    assert calls[0].get_header("Authorization") == f"Bearer {API_TOKEN}"
    assert store.get_github_repository_selection("101") == {
        "repository_id": 7001,
        "repository_name": "server-name",
        "full_repository_name": "github-owner/server-name",
        "owner_login": "github-owner",
        "is_private": True,
        "default_branch": "main",
        "updated_at": body["updated_at"],
    }
    assert store.get_github_repository_selection("202") is None


def test_unavailable_repository_is_not_saved(selection_api, monkeypatch):
    client, store = selection_api
    session_id, csrf = add_session(store)
    message = Message()
    message["X-Private"] = API_TOKEN

    def fake_open(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://api.github.com/repositories/7001",
            404,
            "private response body",
            message,
            io.BytesIO(f"private {API_TOKEN}".encode()),
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = client.put(
        "/auth/github/selected-repository",
        json={"repository_id": 7001},
        headers=request_headers(csrf),
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert API_TOKEN not in response.text
    assert "private response body" not in response.text
    assert store.get_github_repository_selection("101") is None


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        ({"X-CSRF-Token": "csrf-101"}, 403),
        ({"Origin": "https://attacker.example", "X-CSRF-Token": "csrf-101"}, 403),
        ({"Origin": ORIGIN}, 403),
        (request_headers("wrong-csrf"), 403),
    ],
)
@pytest.mark.parametrize("method", ["put", "delete"])
def test_mutations_require_valid_origin_and_csrf(
    selection_api, monkeypatch, headers, expected_status, method
):
    client, store = selection_api
    session_id, _csrf = add_session(store)
    calls = []
    monkeypatch.setattr(
        repositories, "_open_url", lambda *_args, **_kwargs: calls.append(True)
    )
    response = getattr(client, method)(
        "/auth/github/selected-repository",
        **({"json": {"repository_id": 7001}} if method == "put" else {}),
        headers=headers,
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "no-store"
    assert calls == []


def test_get_is_owner_scoped_and_no_store(selection_api):
    client, store = selection_api
    first_id, _ = add_session(store, user_id="101")
    second_id, _ = add_session(store, user_id="202")
    store.save_github_repository_selection(
        "101", repository_id=111, repository_name="one", full_repository_name="one/one",
        owner_login="one", is_private=False, default_branch="main", now=100,
    )
    store.save_github_repository_selection(
        "202", repository_id=222, repository_name="two", full_repository_name="two/two",
        owner_login="two", is_private=True, default_branch="trunk", now=200,
    )

    first = client.get(
        "/auth/github/selected-repository", cookies={SESSION_COOKIE: first_id}
    )
    second = client.get(
        "/auth/github/selected-repository", cookies={SESSION_COOKIE: second_id}
    )

    assert first.status_code == second.status_code == 200
    assert first.headers["cache-control"] == second.headers["cache-control"] == "no-store"
    assert first.json()["repository_id"] == 111
    assert second.json()["repository_id"] == 222


def test_accounts_cannot_replace_or_delete_each_others_selections(selection_api, monkeypatch):
    client, store = selection_api
    first_id, first_csrf = add_session(store, user_id="101")
    second_id, second_csrf = add_session(store, user_id="202")
    store.save_github_repository_selection(
        "101", repository_id=111, repository_name="one", full_repository_name="one/one",
        owner_login="one", is_private=False, default_branch="main", now=100,
    )
    store.save_github_repository_selection(
        "202", repository_id=222, repository_name="two", full_repository_name="two/two",
        owner_login="two", is_private=True, default_branch="trunk", now=200,
    )
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(json.dumps(github_repository(333)).encode()),
    )

    replaced = client.put(
        "/auth/github/selected-repository?github_user_id=101",
        json={"repository_id": 333, "owner_id": "101"},
        headers=request_headers(second_csrf),
        cookies={SESSION_COOKIE: second_id},
    )
    deleted = client.delete(
        "/auth/github/selected-repository?github_user_id=202",
        headers=request_headers(first_csrf),
        cookies={SESSION_COOKIE: first_id},
    )

    assert replaced.status_code == deleted.status_code == 200
    assert store.get_github_repository_selection("101") is None
    assert store.get_github_repository_selection("202")["repository_id"] == 333


@pytest.mark.parametrize(
    ("status", "expected_status"), [(401, 401), (403, 403), (422, 502)]
)
def test_upstream_errors_are_normalized_and_do_not_leak(
    selection_api, monkeypatch, status, expected_status
):
    client, store = selection_api
    session_id, csrf = add_session(store)
    message = Message()
    if status == 403:
        message["Retry-After"] = "17"

    def fake_open(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://api.github.com/repositories/7001", status, "secret message",
            message, io.BytesIO(f"private body {API_TOKEN} {REFRESH_TOKEN}".encode()),
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = client.put(
        "/auth/github/selected-repository",
        json={"repository_id": 7001},
        headers=request_headers(csrf),
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == (429 if status == 403 else expected_status)
    assert response.headers["cache-control"] == "no-store"
    assert API_TOKEN not in response.text and REFRESH_TOKEN not in response.text
    assert "private body" not in response.text and "secret message" not in response.text


def test_timeout_and_malformed_upstream_response_fail_safely(selection_api, monkeypatch):
    client, store = selection_api
    session_id, csrf = add_session(store)

    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(TimeoutError(API_TOKEN)),
    )
    timeout = client.put(
        "/auth/github/selected-repository", json={"repository_id": 7001},
        headers=request_headers(csrf), cookies={SESSION_COOKIE: session_id},
    )
    assert timeout.status_code == 502
    assert API_TOKEN not in timeout.text
    assert timeout.headers["cache-control"] == "no-store"

    monkeypatch.setattr(
        repositories, "_open_url", lambda *_args, **_kwargs: FakeResponse(b"not json")
    )
    malformed = client.put(
        "/auth/github/selected-repository", json={"repository_id": 7001},
        headers=request_headers(csrf), cookies={SESSION_COOKIE: session_id},
    )
    assert malformed.status_code == 502
    assert malformed.headers["cache-control"] == "no-store"
    assert store.get_github_repository_selection("101") is None


@pytest.mark.parametrize("method", ["get", "put", "delete"])
def test_database_failures_are_safe(selection_api, monkeypatch, method):
    client, store = selection_api
    session_id, csrf = add_session(store)
    if method == "get":
        monkeypatch.setattr(
            store,
            "get_github_repository_selection",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AuthStoreError("private database path")
            ),
        )
    elif method == "put":
        monkeypatch.setattr(
            repositories,
            "_open_url",
            lambda *_args, **_kwargs: FakeResponse(json.dumps(github_repository()).encode()),
        )
        monkeypatch.setattr(
            store,
            "save_github_repository_selection",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AuthStoreError("private database path")
            ),
        )
    else:
        monkeypatch.setattr(
            store,
            "delete_github_repository_selection",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AuthStoreError("private database path")
            ),
        )

    response = getattr(client, method)(
        "/auth/github/selected-repository",
        **({"json": {"repository_id": 7001}} if method == "put" else {}),
        **({"headers": request_headers(csrf)} if method != "get" else {}),
        cookies={SESSION_COOKIE: session_id},
    )

    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert "private database path" not in response.text
