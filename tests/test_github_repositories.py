import asyncio
import io
import json
import socket
import time
import urllib.error
from email.message import Message

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.auth_store import AuthStore
from backend import github_auth
from backend import github_repositories as repositories


ACCESS_TOKEN = "access-token-that-must-never-appear-in-errors"
API_URL = "https://api.github.com/user/repos"
SESSION_ID = "repository-test-session"
REFRESH_TOKEN = "refresh-token-that-must-never-appear-in-responses"


class FakeResponse:
    def __init__(self, body, *, status=200, headers=None):
        self.status = status
        self.headers = headers or {}
        self._body = body

    def read(self, size=-1):
        if size < 0:
            body, self._body = self._body, b""
            return body
        body, self._body = self._body[:size], self._body[size:]
        return body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def fake_http_error(status, *, headers=None, body=None):
    message = Message()
    for key, value in (headers or {}).items():
        message[key] = str(value)
    return urllib.error.HTTPError(
        API_URL,
        status,
        "sensitive server message",
        message,
        io.BytesIO(body or ACCESS_TOKEN.encode()),
    )


def make_client():
    return repositories.GitHubAPIClient(
        ACCESS_TOKEN,
        github_user_id="101",
        github_login="test-user",
    )


@pytest.fixture
def repository_app(monkeypatch, tmp_path):
    monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None))
    store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    app = FastAPI()
    app.middleware("http")(repositories.no_store_repository_list)
    app.include_router(repositories.router)
    return TestClient(app), store


def add_authenticated_session(store, *, expired=False):
    now = int(time.time())
    store.create_session(
        session_id=SESSION_ID,
        csrf_token="csrf-token",
        github_user_id="101",
        github_login="authenticated-user",
        access_token=ACCESS_TOKEN,
        refresh_token=REFRESH_TOKEN,
        access_expires_at=now + (3600 if not expired else -3600),
        refresh_expires_at=now + 86400,
        expires_at=now + (7200 if not expired else -1),
        now=now,
    )


def repository_payload(**overrides):
    repository = {
        "id": 12345,
        "name": "private-project",
        "full_name": "owner/private-project",
        "private": True,
        "description": "Repository description",
        "default_branch": "main",
        "updated_at": "2026-12-01T10:00:00Z",
        "owner": {"login": "owner", "id": 987},
        "clone_url": "https://github.com/owner/private-project.git",
        "permissions": {"admin": True},
        "html_url": "https://github.com/owner/private-project",
        "access_token": ACCESS_TOKEN,
        "refresh_token": REFRESH_TOKEN,
    }
    repository.update(overrides)
    return repository


def test_client_factory_uses_existing_session_and_refresh_aware_token_path(monkeypatch):
    request = github_auth.Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/auth/github/repositories",
            "raw_path": b"/auth/github/repositories",
            "query_string": b"",
            "headers": [(b"cookie", b"devpilot_session=session-value")],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8000),
        }
    )
    identity = github_auth.AuthenticatedGitHubSession("101", "test-user")
    session = {"github_user_id": "101", "access_token": "expired-token"}
    store = object()
    access_calls = []
    monkeypatch.setattr(github_auth, "require_github_session", lambda _request: _async_value(identity))
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    monkeypatch.setattr(
        github_auth,
        "_valid_session",
        lambda _request, _store: _async_value(("session-value", session)),
    )

    async def access_token_for_session(actual_store, session_id, actual_session):
        access_calls.append((actual_store, session_id, actual_session))
        return actual_session, ACCESS_TOKEN

    monkeypatch.setattr(github_auth, "_access_token_for_session", access_token_for_session)
    client = asyncio.run(repositories.GitHubAPIClient.from_request(request))

    assert access_calls == [(store, "session-value", session)]
    assert client.github_user_id == "101"
    assert not hasattr(client, "access_token")
    assert not hasattr(client, "refresh_token")


async def _async_value(value):
    return value


def test_get_accepts_json_object_and_uses_bearer_token_and_timeout(monkeypatch):
    calls = []

    def fake_open(request, *, timeout):
        calls.append((request, timeout))
        return FakeResponse(b'{"id": 101, "login": "test-user"}')

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = asyncio.run(make_client().get(API_URL))

    assert response.data == {"id": 101, "login": "test-user"}
    assert response.status_code == 200
    assert calls[0][0].get_header("Authorization") == f"Bearer {ACCESS_TOKEN}"
    assert calls[0][1] == repositories.REQUEST_TIMEOUT_SECONDS


def test_get_accepts_json_array_and_preserves_response_headers(monkeypatch):
    link = '<https://api.github.com/user/repos?page=2&per_page=100>; rel="next"'
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(
            b'[{"id": 1}, {"id": 2}]', headers={"Link": link, "X-Trace-Id": "trace-1"}
        ),
    )
    response = asyncio.run(make_client().get(API_URL))

    assert response.data == [{"id": 1}, {"id": 2}]
    assert response.header("link") == link
    assert response.header("x-trace-id") == "trace-1"


@pytest.mark.parametrize(
    "url",
    [
        "http://api.github.com/user/repos",
        "https://api.github.com.evil.example/user/repos",
        "https://evil.example/user/repos",
        "https://user:pass@api.github.com/user/repos",
        "https://api.github.com:444/user/repos",
    ],
)
def test_untrusted_api_urls_are_rejected_before_transport(monkeypatch, url):
    called = []
    monkeypatch.setattr(repositories, "_open_url", lambda *_args, **_kwargs: called.append(True))

    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(url))

    assert error.value.code == "invalid_url"
    assert called == []


def test_next_page_url_is_validated_and_unexpected_host_is_rejected():
    valid = '<https://api.github.com/user/repos?page=2>; rel="next"'
    invalid = '<https://attacker.example/collect?page=2>; rel="next"'

    assert repositories._next_page_url(valid) == "https://api.github.com/user/repos?page=2"
    with pytest.raises(repositories.GitHubAPIError) as error:
        repositories._next_page_url(invalid)
    assert error.value.code == "invalid_url"


def test_redirects_are_not_followed_and_are_sanitized(monkeypatch):
    handlers = []
    calls = []

    class FakeOpener:
        def open(self, _request, *, timeout):
            calls.append(timeout)
            raise fake_http_error(302, headers={"Location": "https://evil.example/"})

    def build_opener(*registered_handlers):
        handlers.extend(registered_handlers)
        return FakeOpener()

    monkeypatch.setattr(repositories.urllib.request, "build_opener", build_opener)
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert handlers[0] is repositories._RejectRedirectHandler
    assert handlers[0]().redirect_request(
        None, None, 302, "Found", {}, "https://evil.example/"
    ) is None
    assert calls == [repositories.REQUEST_TIMEOUT_SECONDS]
    assert error.value.code == "redirect_rejected"
    assert ACCESS_TOKEN not in str(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize("per_page", [0, 101, True, 1.5, "100"])
def test_page_size_must_be_integer_between_one_and_one_hundred(per_page):
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().paginate(API_URL, per_page=per_page))

    assert error.value.code == "invalid_page_size"


def test_page_size_in_request_url_is_also_bounded(monkeypatch):
    called = []
    monkeypatch.setattr(repositories, "_open_url", lambda *_args, **_kwargs: called.append(True))
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(f"{API_URL}?per_page=101"))
    assert error.value.code == "invalid_page_size"
    assert called == []


def test_pagination_follows_safe_next_links_and_applies_page_size(monkeypatch):
    calls = []

    def fake_open(request, *, timeout):
        calls.append((request.full_url, timeout))
        if len(calls) == 1:
            return FakeResponse(
                b'[{"id": 1}]',
                headers={"Link": '<https://api.github.com/user/repos?page=2>; rel="next"'},
            )
        return FakeResponse(b'[{"id": 2}]')

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    result = asyncio.run(make_client().paginate(API_URL, per_page=25, max_pages=2))

    assert result == [{"id": 1}, {"id": 2}]
    assert "per_page=25" in calls[0][0]
    assert "per_page=25" in calls[1][0]
    assert len(calls) == 2


def test_pagination_limit_is_bounded_and_never_returns_partial_results(monkeypatch):
    calls = []

    def fake_open(_request, *, timeout):
        calls.append(timeout)
        page = len(calls) + 1
        return FakeResponse(
            b"[]",
            headers={"Link": f'<https://api.github.com/user/repos?page={page}>; rel="next"'},
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().paginate(API_URL, max_pages=2))

    assert error.value.code == "pagination_limit"
    assert len(calls) == 2


def test_pagination_limit_argument_cannot_exceed_global_bound():
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(
            make_client().paginate(
                API_URL, max_pages=repositories.MAX_PAGINATION_PAGES + 1
            )
        )
    assert error.value.code == "invalid_pagination_limit"


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [(401, "unauthorized"), (403, "forbidden"), (404, "not_found"), (422, "validation_failed")],
)
def test_http_errors_are_normalized_without_response_secrets(
    monkeypatch, status, expected_code
):
    def fake_open(*_args, **_kwargs):
        raise fake_http_error(status, body=f"private body {ACCESS_TOKEN}".encode())

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert error.value.code == expected_code
    assert error.value.status_code == status
    assert ACCESS_TOKEN not in str(error.value)
    assert ACCESS_TOKEN not in repr(error.value.__dict__)
    assert error.value.__context__ is None


def test_rate_limit_errors_include_only_safe_retry_metadata(monkeypatch):
    def fake_open(*_args, **_kwargs):
        raise fake_http_error(
            403,
            headers={
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "1893456000",
                "Retry-After": "45",
                "X-Private-Header": ACCESS_TOKEN,
            },
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert error.value.code == "rate_limited"
    assert error.value.retry_after == 45
    assert error.value.rate_limit_reset == 1893456000
    assert ACCESS_TOKEN not in str(error.value)
    assert ACCESS_TOKEN not in repr(error.value.__dict__)
    assert error.value.__context__ is None


def test_429_is_normalized_as_rate_limit(monkeypatch):
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(fake_http_error(429)),
    )
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))
    assert error.value.code == "rate_limited"


@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (socket.timeout(ACCESS_TOKEN), "timeout"),
        (urllib.error.URLError(ACCESS_TOKEN), "network_error"),
        (OSError(ACCESS_TOKEN), "network_error"),
    ],
)
def test_timeout_and_network_failures_do_not_expose_exception_text(
    monkeypatch, failure, expected_code
):
    def fake_open(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert error.value.code == expected_code
    assert ACCESS_TOKEN not in str(error.value)
    assert ACCESS_TOKEN not in repr(error.value.__dict__)
    assert error.value.__context__ is None


def test_malformed_json_is_normalized_without_echoing_body(monkeypatch):
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(f"not-json {ACCESS_TOKEN}".encode()),
    )
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert error.value.code == "malformed_json"
    assert ACCESS_TOKEN not in str(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize("body", [b'"token-value"', b"null", b"42", b"true"])
def test_unexpected_json_shapes_are_rejected(monkeypatch, body):
    monkeypatch.setattr(
        repositories, "_open_url", lambda *_args, **_kwargs: FakeResponse(body)
    )
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().get(API_URL))

    assert error.value.code == "unexpected_response"


def test_paginated_response_must_be_a_json_array(monkeypatch):
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(b'{"repositories": []}'),
    )
    with pytest.raises(repositories.GitHubAPIError) as error:
        asyncio.run(make_client().paginate(API_URL))
    assert error.value.code == "unexpected_response"


def test_repository_listing_rejects_missing_session_without_github_calls(
    repository_app, monkeypatch
):
    test_client, _store = repository_app
    calls = []
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: calls.append(True),
    )
    monkeypatch.setattr(
        github_auth,
        "_access_token_for_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Unauthenticated requests must not retrieve tokens.")
        ),
    )

    response = test_client.get("/auth/github/repositories")

    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert calls == []


def test_repository_listing_rejects_expired_session_without_github_calls(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store, expired=True)
    calls = []
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: calls.append(True),
    )

    response = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert calls == []
    assert store.get_session(SESSION_ID) is None


def test_repository_listing_returns_only_allowlisted_metadata_and_next_page(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store)
    calls = []
    link = '<https://api.github.com/user/repos?page=2&per_page=50>; rel="next"'

    def fake_open(request, *, timeout):
        calls.append((request, timeout))
        return FakeResponse(
            json.dumps([repository_payload()]).encode(),
            headers={"Link": link},
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = test_client.get(
        "/auth/github/repositories?page=1&per_page=50",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["page"] == 1
    assert body["per_page"] == 50
    assert body["has_next_page"] is True
    assert body["repositories"] == [{
        "id": 12345,
        "name": "private-project",
        "full_name": "owner/private-project",
        "private": True,
        "description": "Repository description",
        "default_branch": "main",
        "updated_at": "2026-12-01T10:00:00Z",
        "owner_login": "owner",
    }]
    assert set(body["repositories"][0]) == {
        "id", "name", "full_name", "private", "description",
        "default_branch", "updated_at", "owner_login",
    }
    assert ACCESS_TOKEN not in response.text
    assert REFRESH_TOKEN not in response.text
    assert "permissions" not in response.text
    assert calls[0][0].full_url == f"{API_URL}?page=1&per_page=50"
    assert calls[0][0].get_header("Authorization") == f"Bearer {ACCESS_TOKEN}"
    assert calls[0][1] == repositories.REQUEST_TIMEOUT_SECONDS
    assert len(calls) == 1


def test_repository_listing_uses_server_session_not_browser_identity(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store)
    calls = []

    def fake_open(request, *, timeout):
        calls.append(request)
        return FakeResponse(b"[]")

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = test_client.get(
        "/auth/github/repositories?github_user_id=999&username=attacker&page=3",
        headers={"X-GitHub-User-ID": "888", "X-GitHub-Username": "attacker"},
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 200
    assert response.json()["page"] == 3
    assert calls[0].full_url == f"{API_URL}?page=3&per_page=50"
    assert calls[0].get_header("Authorization") == f"Bearer {ACCESS_TOKEN}"


@pytest.mark.parametrize(
    ("query", "expected_status"),
    [
        ("page=0", 422),
        ("page=-1", 422),
        ("page=not-a-number", 422),
        ("page=2147483648", 422),
        ("per_page=0", 422),
        ("per_page=101", 422),
        ("per_page=not-a-number", 422),
    ],
)
def test_repository_listing_validates_page_inputs(
    repository_app, monkeypatch, query, expected_status
):
    test_client, store = repository_app
    add_authenticated_session(store)
    calls = []
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: calls.append(True),
    )

    response = test_client.get(
        f"/auth/github/repositories?{query}",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "no-store"
    assert calls == []


@pytest.mark.parametrize(
    ("upstream_status", "expected_status"),
    [(401, 401), (403, 403), (404, 404), (422, 502)],
)
def test_repository_listing_normalizes_upstream_http_errors_without_leaks(
    repository_app, monkeypatch, upstream_status, expected_status
):
    test_client, store = repository_app
    add_authenticated_session(store)

    def fake_open(*_args, **_kwargs):
        raise fake_http_error(
            upstream_status,
            body=f"GitHub private error body {ACCESS_TOKEN} {REFRESH_TOKEN}".encode(),
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "no-store"
    assert ACCESS_TOKEN not in response.text
    assert REFRESH_TOKEN not in response.text
    assert "GitHub private error body" not in response.text


def test_repository_listing_normalizes_rate_limits_and_safe_retry_header(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store)

    def fake_open(*_args, **_kwargs):
        raise fake_http_error(
            403,
            headers={"X-RateLimit-Remaining": "0", "Retry-After": "30"},
            body=f"private {ACCESS_TOKEN}".encode(),
        )

    monkeypatch.setattr(repositories, "_open_url", fake_open)
    response = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "30"
    assert response.headers["cache-control"] == "no-store"
    assert ACCESS_TOKEN not in response.text


@pytest.mark.parametrize(
    "failure",
    [socket.timeout("private timeout"), urllib.error.URLError("private network error")],
)
def test_repository_listing_normalizes_timeout_and_network_failure(
    repository_app, monkeypatch, failure
):
    test_client, store = repository_app
    add_authenticated_session(store)
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(failure),
    )

    response = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 502
    assert response.headers["cache-control"] == "no-store"
    assert ACCESS_TOKEN not in response.text
    assert "private timeout" not in response.text
    assert "private network error" not in response.text


def test_repository_listing_rejects_malformed_json_and_unexpected_structure(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store)
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(
            f"not-json {ACCESS_TOKEN}".encode()
        ),
    )

    malformed = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )
    assert malformed.status_code == 502
    assert malformed.headers["cache-control"] == "no-store"
    assert ACCESS_TOKEN not in malformed.text

    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(b'{"repositories": []}'),
    )
    unexpected = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )
    assert unexpected.status_code == 502
    assert unexpected.headers["cache-control"] == "no-store"


def test_invalid_repository_metadata_fails_instead_of_returning_partial_results(
    repository_app, monkeypatch
):
    test_client, store = repository_app
    add_authenticated_session(store)
    malformed_repository = repository_payload(name=None)
    monkeypatch.setattr(
        repositories,
        "_open_url",
        lambda *_args, **_kwargs: FakeResponse(
            json.dumps([repository_payload(), malformed_repository]).encode()
        ),
    )

    response = test_client.get(
        "/auth/github/repositories",
        cookies={github_auth.SESSION_COOKIE: SESSION_ID},
    )

    assert response.status_code == 502
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["detail"] == "GitHub returned an unexpected response."


@pytest.mark.parametrize("headers", [{}, {"Content-Length": "invalid"}, {"Content-Length": "999x"}])
def test_response_streaming_accepts_missing_or_invalid_length(headers, monkeypatch):
    monkeypatch.setattr(repositories, "MAX_RESPONSE_BYTES", 128)
    body = b'{"ok":true}'
    response = repositories._read_response(FakeResponse(body, headers=headers))
    assert isinstance(response, repositories.GitHubAPIResponse)
    assert response.data == {"ok": True}


def test_response_streaming_rejects_oversized_actual_and_declared_lengths(monkeypatch):
    monkeypatch.setattr(repositories, "MAX_RESPONSE_BYTES", 16)
    actual = repositories._read_response(FakeResponse(b"x" * 17))
    declared = repositories._read_response(
        FakeResponse(b"{}", headers={"Content-Length": "17"})
    )
    assert isinstance(actual, repositories.GitHubAPIError)
    assert actual.code == "response_too_large"
    assert isinstance(declared, repositories.GitHubAPIError)
    assert declared.code == "response_too_large"


def test_response_streaming_rejects_inconsistent_length_and_closes_on_failure(monkeypatch):
    monkeypatch.setattr(repositories, "MAX_RESPONSE_BYTES", 128)
    response = FakeResponse(b"{}", headers={"Content-Length": "3"})
    result = repositories._read_response(response)
    assert isinstance(result, repositories.GitHubAPIError)
    assert result.code == "unexpected_response"

    class CloseTracked(FakeResponse):
        closed = False

        def __exit__(self, *_args):
            self.closed = True

    tracked = CloseTracked(b"x" * 129)
    monkeypatch.setattr(repositories, "_open_url", lambda *_args, **_kwargs: tracked)
    with pytest.raises(repositories.GitHubAPIError):
        repositories._perform_get(API_URL, ACCESS_TOKEN, 1)
    assert tracked.closed
