import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from http.cookies import SimpleCookie

import pytest
from cryptography.fernet import Fernet

from backend.auth_store import AuthStore, AuthStoreError
from backend import github_auth


_WINDOWS_SECURE_PATH = AuthStore._secure_path


@pytest.fixture(autouse=True)
def use_portable_auth_storage_permissions(monkeypatch):
    # These tests use temporary SQLite databases; ACL semantics are covered by
    # the dedicated mocked Windows tests below.
    if os.name == "nt":
        monkeypatch.setattr(AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None))


def make_store(tmp_path):
    key = Fernet.generate_key().decode("ascii")
    return AuthStore(tmp_path / "auth.sqlite3", key), key


def add_session(store, *, session_id="session-one", user_id="101", now=None):
    store.create_session(
        session_id=session_id,
        csrf_token=f"csrf-{session_id}",
        github_user_id=user_id,
        github_login=f"user-{user_id}",
        access_token=f"access-{session_id}-secret",
        refresh_token=f"refresh-{session_id}-secret",
        access_expires_at=(now or int(time.time())) + 3600,
        refresh_expires_at=(now or int(time.time())) + 86400,
        expires_at=(now or int(time.time())) + 7200,
        now=now,
    )


def make_request(*, cookies=None, headers=(), path="/auth/github/callback", query_string=b""):
    cookie_header = "; ".join(f"{key}={value}" for key, value in (cookies or {}).items())
    request_headers = list(headers)
    if cookie_header:
        request_headers.append((b"cookie", cookie_header.encode("ascii")))
    return github_auth.Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": query_string,
            "headers": request_headers,
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8000),
        }
    )


def configure_github(monkeypatch, tmp_path):
    store, key = make_store(tmp_path)
    monkeypatch.setenv("GITHUB_APP_CLIENT_ID", "test-client")
    monkeypatch.setenv("GITHUB_APP_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv(
        "GITHUB_APP_CALLBACK_URL", "http://127.0.0.1:8000/auth/github/callback"
    )
    monkeypatch.setenv("GITHUB_TOKEN_ENCRYPTION_KEY", key)
    monkeypatch.setenv("DEV_PILOT_FRONTEND_ORIGIN", "http://127.0.0.1:5173")
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    return store


def test_pkce_pair_uses_s256_and_unpadded_base64url():
    verifier, challenge = github_auth._pkce_pair()
    expected = github_auth.base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    assert len(verifier) >= 43
    assert challenge == expected
    assert "=" not in challenge


def test_login_persists_state_and_sets_short_lived_httponly_cookie(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    response = asyncio.run(github_auth.github_login(make_request(path="/auth/github/login")))
    assert response.status_code == 302
    location = response.headers["location"]
    query = github_auth.urllib.parse.parse_qs(github_auth.urlparse(location).query)
    state = query["state"][0]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["offline_access"]
    verifier = store.consume_oauth_state(state)
    expected = github_auth.base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    assert query["code_challenge"] == [expected]
    cookies = response.headers.getlist("set-cookie")
    state_cookie = next(cookie for cookie in cookies if cookie.startswith(github_auth.STATE_COOKIE))
    assert "httponly" in state_cookie.lower()
    assert "samesite=lax" in state_cookie.lower()
    assert f"max-age={github_auth.STATE_TTL_SECONDS}" in state_cookie.lower()


def test_login_sets_secure_cookie_for_https_callback(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_APP_CALLBACK_URL", "https://api.example.test/auth/github/callback")
    monkeypatch.setenv("DEV_PILOT_FRONTEND_ORIGIN", "https://app.example.test")
    monkeypatch.setattr(github_auth, "_store", lambda: store)
    response = asyncio.run(github_auth.github_login(make_request(path="/auth/github/login")))
    state_cookie = next(
        cookie
        for cookie in response.headers.getlist("set-cookie")
        if cookie.startswith(github_auth.STATE_COOKIE)
    )
    assert "secure" in state_cookie.lower()


def test_oauth_state_is_hashed_encrypted_one_time_and_expires(tmp_path):
    store, _ = make_store(tmp_path)
    state = "state-value-that-must-not-be-stored"
    verifier = "pkce-verifier-that-must-be-encrypted"
    store.create_oauth_state(state, verifier, now=100, ttl=10)

    raw_database = (tmp_path / "auth.sqlite3").read_bytes()
    assert state.encode() not in raw_database
    assert verifier.encode() not in raw_database
    with sqlite3.connect(tmp_path / "auth.sqlite3") as connection:
        saved_hash = connection.execute("SELECT state_hash FROM oauth_states").fetchone()[0]
    assert saved_hash == hashlib.sha256(state.encode()).hexdigest()
    assert store.consume_oauth_state(state, now=109) == verifier
    assert store.consume_oauth_state(state, now=109) is None

    store.create_oauth_state("expired", verifier, now=100, ttl=10)
    assert store.consume_oauth_state("expired", now=110) is None

def test_session_tokens_are_encrypted_and_decrypt_with_configured_key(tmp_path):
    store, key = make_store(tmp_path)
    add_session(store)
    raw_database = (tmp_path / "auth.sqlite3").read_bytes()
    assert b"access-session-one-secret" not in raw_database
    assert b"refresh-session-one-secret" not in raw_database

    session = store.get_session("session-one")
    assert session["access_token"] == "access-session-one-secret"
    assert session["refresh_token"] == "refresh-session-one-secret"
    assert session["github_user_id"] == "101"
    assert store.hash_identifier("session-one").encode() in raw_database

    wrong_key_store = AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())
    with pytest.raises(AuthStoreError):
        wrong_key_store.get_session("session-one")


def test_expired_sessions_are_rejected_and_cleaned(tmp_path):
    store, _ = make_store(tmp_path)
    add_session(store, now=100)
    assert store.get_session("session-one", now=7300) is None
    assert store.count_sessions_for_user("101", now=7300) == 0


def test_sessions_are_isolated_by_opaque_session_id(tmp_path):
    store, _ = make_store(tmp_path)
    add_session(store, session_id="session-one", user_id="101")
    add_session(store, session_id="session-two", user_id="202")
    first = store.get_session("session-one")
    second = store.get_session("session-two")
    assert first["github_user_id"] == "101"
    assert first["access_token"] == "access-session-one-secret"
    assert second["github_user_id"] == "202"
    assert second["access_token"] == "access-session-two-secret"
    assert store.get_session("not-a-session") is None


def test_required_github_session_rejects_missing_cookie(monkeypatch, tmp_path):
    configure_github(monkeypatch, tmp_path)
    request = make_request(path="/auth/github/repositories")

    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.require_github_session(request))

    assert error.value.status_code == 401


def test_required_github_session_rejects_expired_session(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store, now=100)
    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        path="/auth/github/repositories",
    )

    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.require_github_session(request))

    assert error.value.status_code == 401
    assert store.get_session("session-one") is None


def test_required_github_session_rejects_disconnected_session(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    store.delete_session("session-one")
    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        path="/auth/github/repositories",
    )

    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.require_github_session(request))

    assert error.value.status_code == 401


def test_required_github_session_rejects_invalid_server_identity(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    with sqlite3.connect(store.database_path) as connection:
        connection.execute(
            "UPDATE auth_sessions SET github_user_id = ?",
            ("not-a-numeric-github-id",),
        )
    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        path="/auth/github/repositories",
    )

    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.require_github_session(request))

    assert error.value.status_code == 401
    assert store.get_session("session-one") is None


def test_required_github_session_returns_server_identity_and_ignores_client_identity(
    monkeypatch, tmp_path
):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    store.update_tokens(
        session["session_hash"],
        access_token=session["access_token"],
        refresh_token=session["refresh_token"],
        access_expires_at=int(time.time()) - 1,
        refresh_expires_at=int(time.time()) + 86400,
    )
    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        headers=[(b"x-github-user-id", b"999"), (b"x-github-username", b"attacker")],
        path="/auth/github/repositories",
        query_string=b"github_user_id=888&username=attacker",
    )

    def unexpected_github_call(*_args, **_kwargs):
        raise AssertionError("The session helper must not call GitHub or refresh tokens.")

    monkeypatch.setattr(github_auth, "_github_request", unexpected_github_call)
    monkeypatch.setattr(github_auth, "_access_token_for_session", unexpected_github_call)
    monkeypatch.setattr(github_auth, "_refresh_access_token", unexpected_github_call)
    authenticated = asyncio.run(github_auth.require_github_session(request))

    assert authenticated.github_user_id == "101"
    assert authenticated.github_login == "user-101"
    assert not hasattr(authenticated, "access_token")
    assert not hasattr(authenticated, "refresh_token")


def test_status_returns_identity_and_csrf_but_never_oauth_tokens(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        path="/auth/github/status",
    )
    response = asyncio.run(github_auth.github_status(request))
    data = json.loads(response.body)
    assert data["connected"] is True
    assert data["user"] == {"id": "101", "login": "user-101"}
    assert data["csrf_token"]
    assert "access-session-one-secret" not in response.body.decode("utf-8")
    assert "refresh-session-one-secret" not in response.body.decode("utf-8")
    assert store.get_session("session-one")["csrf_hash"] == AuthStore.hash_identifier(
        data["csrf_token"]
    )


def test_expired_access_token_is_refreshed_and_rotated_under_store_lock(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    now = int(time.time())
    store.update_tokens(
        session["session_hash"],
        access_token=session["access_token"],
        refresh_token=session["refresh_token"],
        access_expires_at=now + 1,
        refresh_expires_at=now + 86400,
    )
    refresh_calls = []

    def fake_refresh(refresh_token, config):
        refresh_calls.append((refresh_token, config["client_id"]))
        return {
            "access_token": "rotated-access-token",
            "refresh_token": "rotated-refresh-token",
            "expires_in": 3600,
            "refresh_token_expires_in": 86400,
        }

    monkeypatch.setattr(github_auth, "_refresh_access_token", fake_refresh)
    refreshed, token = asyncio.run(
        github_auth._access_token_for_session(store, "session-one", store.get_session("session-one"))
    )
    assert token == "rotated-access-token"
    assert refreshed["refresh_token"] == "rotated-refresh-token"
    assert refresh_calls == [("refresh-session-one-secret", "test-client")]
    assert store.get_session("session-one")["refresh_lock_until"] == 0


@pytest.mark.parametrize("expiry", [None, "bad", 0, -1])
def test_missing_or_invalid_access_expiry_fails_closed(monkeypatch, tmp_path, expiry):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    store.update_tokens(session["session_hash"], access_token=session["access_token"],
                        refresh_token=session["refresh_token"], access_expires_at=expiry,
                        refresh_expires_at=session["refresh_expires_at"])
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth._access_token_for_session(store, "session-one", store.get_session("session-one")))
    assert error.value.status_code == 401
    assert store.get_session("session-one") is None


@pytest.mark.parametrize("expiry", [None, "bad", 0, -1, True, 1.5])
def test_github_expiry_parser_rejects_missing_or_invalid_values(expiry):
    with pytest.raises(github_auth.GitHubAuthError):
        github_auth._expiry({"expires_in": expiry}, "expires_in", 100)


@pytest.mark.parametrize("replacement", [
    {"access_token": "new-access", "expires_in": 3600, "refresh_token_expires_in": 86400},
    {"access_token": "new-access", "refresh_token": "", "expires_in": 3600, "refresh_token_expires_in": 86400},
    {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": None, "refresh_token_expires_in": 86400},
    {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600, "refresh_token_expires_in": None},
])
def test_incomplete_refresh_rotation_requires_reauthorization(monkeypatch, tmp_path, replacement):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    store.update_tokens(session["session_hash"], access_token=session["access_token"],
                        refresh_token=session["refresh_token"], access_expires_at=int(time.time()) + 1,
                        refresh_expires_at=int(time.time()) + 86400)
    used_refresh_tokens = []
    def fake_refresh(refresh_token, _config):
        used_refresh_tokens.append(refresh_token)
        return replacement
    monkeypatch.setattr(github_auth, "_refresh_access_token", fake_refresh)
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth._access_token_for_session(store, "session-one", store.get_session("session-one")))
    assert error.value.status_code == 401
    assert used_refresh_tokens == ["refresh-session-one-secret"]
    assert store.get_session("session-one") is None


def test_transient_refresh_failure_preserves_session_and_encrypted_credentials(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    store.update_tokens(session["session_hash"], access_token=session["access_token"],
                        refresh_token=session["refresh_token"], access_expires_at=int(time.time()) + 1,
                        refresh_expires_at=int(time.time()) + 86400)
    def failed_refresh(*_args):
        raise github_auth.GitHubAuthError("network unavailable")
    monkeypatch.setattr(github_auth, "_refresh_access_token", failed_refresh)
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth._access_token_for_session(store, "session-one", store.get_session("session-one")))
    assert error.value.status_code == 502
    retained = store.get_session("session-one")
    assert retained is not None
    assert retained["refresh_token"] == "refresh-session-one-secret"


def test_login_rate_limit_is_enforced_and_identifiers_are_hashed(tmp_path):
    store, _ = make_store(tmp_path)
    for _ in range(github_auth.LOGIN_RATE_LIMIT):
        assert store.record_login_attempt("127.0.0.1", now=1200)
    assert not store.record_login_attempt("127.0.0.1", now=1200)
    with sqlite3.connect(store.database_path) as connection:
        saved = connection.execute("SELECT client_hash FROM auth_login_limits").fetchone()[0]
    assert saved == hashlib.sha256(b"127.0.0.1").hexdigest()


def test_login_route_enforces_ten_attempt_limit_and_ignores_forwarded_address(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    request = make_request(
        path="/auth/github/login",
        headers=[(b"x-forwarded-for", b"203.0.113.77")],
    )
    for _ in range(github_auth.LOGIN_RATE_LIMIT):
        assert asyncio.run(github_auth.github_login(request)).status_code == 302
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.github_login(request))
    assert error.value.status_code == 429
    with sqlite3.connect(store.database_path) as connection:
        saved = connection.execute("SELECT client_hash FROM auth_login_limits").fetchone()[0]
    assert saved == hashlib.sha256(b"127.0.0.1").hexdigest()
    assert saved != hashlib.sha256(b"203.0.113.77").hexdigest()


def test_callback_query_is_removed_from_scope_used_by_access_logs():
    callback_scope = {"path": "/auth/github/callback", "query_string": b"code=secret&state=private"}
    github_auth.redact_callback_query_scope(callback_scope)
    assert callback_scope["query_string"] == b""
    assert callback_scope["github_oauth_query_string"] == b"code=secret&state=private"
    unrelated_scope = {"path": "/health", "query_string": b"debug=1"}
    github_auth.redact_callback_query_scope(unrelated_scope)
    assert unrelated_scope["query_string"] == b"debug=1"


def test_callback_asgi_middleware_redacts_access_log_and_preserves_validation(
    monkeypatch, tmp_path, caplog
):
    configure_github(monkeypatch, tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-with-no-network-call")
    from backend.main import redact_github_oauth_callback_query

    code = "authorization-code-must-not-be-logged"
    state = "state-value-must-not-be-logged"
    request = make_request(
        cookies={github_auth.STATE_COOKIE: "different-cookie-state"},
        query_string=f"code={code}&state={state}".encode(),
    )

    async def downstream(scoped_request):
        logging.getLogger("uvicorn.access").info(
            '127.0.0.1 - "%s %s HTTP/1.1"',
            scoped_request.scope["method"],
            scoped_request.scope["path"]
            + ("?" + scoped_request.scope["query_string"].decode()
               if scoped_request.scope["query_string"] else ""),
        )
        return await github_auth.github_callback(scoped_request)

    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        response = asyncio.run(redact_github_oauth_callback_query(request, downstream))
    assert response.status_code == 400
    assert code not in caplog.text
    assert state not in caplog.text
    assert request.scope["github_oauth_query_string"] == f"code={code}&state={state}".encode()


def test_auth_operation_lock_serializes_login_and_disconnect(tmp_path):
    store, _ = make_store(tmp_path)
    token = store.acquire_auth_operation(now=100)
    assert token
    assert not store.acquire_auth_operation(now=101)
    assert not store.release_auth_operation("wrong-token")
    assert store.release_auth_operation(token)
    next_token = store.acquire_auth_operation(now=101)
    assert next_token and next_token != token


def test_windows_acl_failure_is_reported_without_claiming_security(monkeypatch, tmp_path):
    monkeypatch.setattr("backend.auth_store.os.name", "nt")
    monkeypatch.setattr("backend.auth_store.shutil.which", lambda _name: None)
    with pytest.raises(AuthStoreError, match="ACLs could not be verified"):
        _WINDOWS_SECURE_PATH(tmp_path, directory=True)


def _windows_acl_rules(user_sid, *, directory=False, unexpected=False):
    inheritance = "ContainerInherit, ObjectInherit" if directory else "None"
    rules = [
        {"Sid": sid, "Type": "Allow", "Rights": 2032127, "Inherited": False,
         "Inheritance": inheritance, "Propagation": "None"}
        for sid in (user_sid, "S-1-5-18", "S-1-5-32-544")
    ]
    if unexpected:
        rules.append({"Sid": "S-1-5-32-545", "Type": "Allow", "Rights": 2032127,
                      "Inherited": False, "Inheritance": "None", "Propagation": "None"})
    return json.dumps({"Owner": user_sid, "Rules": rules})


@pytest.mark.parametrize("directory", [False, True])
def test_windows_acl_applies_and_verifies_expected_principals(monkeypatch, tmp_path, directory):
    monkeypatch.setattr("backend.auth_store.os.name", "nt")
    monkeypatch.setattr("backend.auth_store.shutil.which", lambda name: f"C:/Windows/{name}.exe")
    calls = []
    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[1:4] == ["/user", "/fo", "csv"]:
            return type("Result", (), {"returncode": 0, "stdout": '"HOST\\sandbox","S-1-5-21-123-456-789-1001"'})()
        if command[0].endswith("icacls.exe"):
            return type("Result", (), {"returncode": 0, "stdout": ""})()
        return type("Result", (), {
            "returncode": 0,
            "stdout": _windows_acl_rules("S-1-5-21-123-456-789-1001", directory=directory),
        })()
    monkeypatch.setattr("backend.auth_store.subprocess.run", fake_run)
    _WINDOWS_SECURE_PATH(tmp_path, directory=directory)
    assert calls[0][0].endswith("whoami.exe")
    permissions = "(OI)(CI)F" if directory else "F"
    assert f"*S-1-5-21-123-456-789-1001:{permissions}" in calls[1]
    assert f"*S-1-5-18:{permissions}" in calls[1]
    assert f"*S-1-5-32-544:{permissions}" in calls[1]
    assert calls[2][0].endswith("powershell.exe")


def test_windows_acl_fails_closed_when_unexpected_principal_remains(monkeypatch, tmp_path):
    monkeypatch.setattr("backend.auth_store.os.name", "nt")
    monkeypatch.setattr("backend.auth_store.shutil.which", lambda name: f"C:/Windows/{name}.exe")
    def fake_run(command, **_kwargs):
        if command[1:4] == ["/user", "/fo", "csv"]:
            return type("Result", (), {"returncode": 0, "stdout": '"HOST\\sandbox","S-1-5-21-123-456-789-1001"'})()
        if command[0].endswith("icacls.exe"):
            return type("Result", (), {"returncode": 0, "stdout": ""})()
        return type("Result", (), {
            "returncode": 0,
            "stdout": _windows_acl_rules("S-1-5-21-123-456-789-1001", unexpected=True),
        })()
    monkeypatch.setattr("backend.auth_store.subprocess.run", fake_run)
    with pytest.raises(AuthStoreError, match="Unexpected Windows ACL permissions"):
        _WINDOWS_SECURE_PATH(tmp_path, directory=False)


@pytest.mark.parametrize("invalid_expiry", [None, "bad", 0, -1, True, 1.5])
def test_invalid_persisted_refresh_expiry_fails_closed(monkeypatch, tmp_path, invalid_expiry):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    session["refresh_expires_at"] = invalid_expiry
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth._access_token_for_session(store, "session-one", session))
    assert error.value.status_code == 401
    assert store.get_session("session-one") is None


def test_missing_persisted_refresh_expiry_fails_closed(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")
    session.pop("refresh_expires_at")
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth._access_token_for_session(store, "session-one", session))
    assert error.value.status_code == 401
    assert store.get_session("session-one") is None


def test_frontend_api_origin_is_configurable_and_disconnect_text_distinguishes_remote_state():
    source = open("frontend/src/App.jsx", encoding="utf-8").read()
    api_source = open("frontend/src/services/api.js", encoding="utf-8").read()
    assert 'import.meta.env.VITE_API_URL || "http://127.0.0.1:8000"' in source + api_source
    assert 'credentials: "include"' in source
    assert "GitHub authorization was revoked." in source
    assert "GitHub revocation could not be confirmed" in source
    assert "GitHub authorization remains active for another DevPilot session." in source


def test_callback_rejects_state_mismatch_and_expired_or_replayed_state(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    response = asyncio.run(
        github_auth.github_callback(
            make_request(cookies={github_auth.STATE_COOKIE: "cookie-state"},
                         query_string=b"code=authorization-code&state=different-state"),
        )
    )
    assert response.status_code == 400

    expired_state = "expired-state"
    store.create_oauth_state(expired_state, "verifier", now=1, ttl=1)
    response = asyncio.run(
        github_auth.github_callback(
            make_request(cookies={github_auth.STATE_COOKIE: expired_state},
                         query_string=f"code=authorization-code&state={expired_state}".encode()),
        )
    )
    assert response.status_code == 400


def test_callback_exchanges_code_server_side_and_stores_account(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    state = "valid-callback-state"
    store.create_oauth_state(state, "stored-pkce-verifier")
    exchange_calls = []

    def fake_exchange(code, verifier, config):
        assert not store.acquire_auth_operation()
        exchange_calls.append((code, verifier, config["client_secret"]))
        return {
            "access_token": "private-access-token",
            "refresh_token": "private-refresh-token",
            "expires_in": 28800,
            "refresh_token_expires_in": 15897600,
        }

    def fake_github_request(url, **kwargs):
        assert url == f"{github_auth.GITHUB_API_URL}/user"
        assert kwargs["headers"]["Authorization"] == "Bearer private-access-token"
        return {"id": 9876, "login": "devpilot-user"}

    monkeypatch.setattr(github_auth, "_exchange_code", fake_exchange)
    monkeypatch.setattr(github_auth, "_github_request", fake_github_request)
    response = asyncio.run(
        github_auth.github_callback(
            make_request(cookies={github_auth.STATE_COOKIE: state},
                         query_string=f"code=temporary-code&state={state}".encode()),
        )
    )
    assert response.status_code == 303
    assert exchange_calls == [("temporary-code", "stored-pkce-verifier", "test-client-secret")]
    cookie = SimpleCookie()
    for set_cookie in response.headers.getlist("set-cookie"):
        cookie.load(set_cookie)
    session_id = cookie[github_auth.SESSION_COOKIE].value
    session = store.get_session(session_id)
    assert session["github_user_id"] == "9876"
    assert session["github_login"] == "devpilot-user"
    assert session["access_token"] == "private-access-token"
    assert "private-access-token" not in response.body.decode("utf-8")
    lock_token = store.acquire_auth_operation()
    assert lock_token
    assert store.release_auth_operation(lock_token)


@pytest.mark.parametrize("token_data", [
    {"access_token": "private-access-token", "refresh_token": "private-refresh-token",
     "refresh_token_expires_in": 1000},
    {"access_token": "private-access-token", "refresh_token": "private-refresh-token",
     "expires_in": 1000},
])
def test_callback_fails_closed_when_expiry_fields_are_missing(monkeypatch, tmp_path, token_data):
    store = configure_github(monkeypatch, tmp_path)
    state = "expiry-state"
    store.create_oauth_state(state, "verifier")
    monkeypatch.setattr(github_auth, "_exchange_code", lambda *_args: token_data)
    monkeypatch.setattr(github_auth, "_github_request", lambda *_args, **_kwargs: {"id": 5, "login": "user"})
    response = asyncio.run(github_auth.github_callback(make_request(
        cookies={github_auth.STATE_COOKIE: state},
        query_string=f"code=secret-code&state={state}".encode(),
    )))
    assert response.status_code == 502
    assert store.count_sessions_for_user("5") == 0
    assert b"secret-code" not in response.body


def test_callback_rejects_duplicate_query_parameters_without_exchange(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    state = "duplicate-state"
    store.create_oauth_state(state, "verifier")
    called = []
    monkeypatch.setattr(github_auth, "_exchange_code", lambda *_args: called.append(True))
    response = asyncio.run(github_auth.github_callback(make_request(
        cookies={github_auth.STATE_COOKIE: state},
        query_string=f"code=one&code=two&state={state}".encode(),
    )))
    assert response.status_code == 400
    assert called == []
    assert store.count_sessions_for_user("5") == 0


def test_disconnect_requires_csrf_and_deletes_session(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    session = store.get_session("session-one")

    async def fake_access_token(_store, _session_id, current_session):
        return current_session, current_session["access_token"]

    monkeypatch.setattr(github_auth, "_access_token_for_session", fake_access_token)
    revoked = []

    def fake_github_request(url, **kwargs):
        assert not store.acquire_auth_operation()
        revoked.append((url, kwargs["payload"]))
        return None

    monkeypatch.setattr(github_auth, "_github_request", fake_github_request)
    bad_request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        headers=[
            (b"origin", b"http://127.0.0.1:5173"),
            (b"x-csrf-token", b"wrong-token"),
        ],
        path="/auth/github/disconnect",
    )
    bad_request.scope["method"] = "POST"
    with pytest.raises(github_auth.HTTPException) as error:
        asyncio.run(github_auth.github_disconnect(bad_request))
    assert error.value.status_code == 403
    assert store.get_session("session-one") is not None

    wrong_origin = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        headers=[
            (b"origin", b"https://attacker.example"),
            (b"x-csrf-token", b"csrf-session-one"),
        ],
        path="/auth/github/disconnect",
    )
    wrong_origin.scope["method"] = "POST"
    with pytest.raises(github_auth.HTTPException) as origin_error:
        asyncio.run(github_auth.github_disconnect(wrong_origin))
    assert origin_error.value.status_code == 403
    assert store.get_session("session-one") is not None

    request = make_request(
        cookies={github_auth.SESSION_COOKIE: "session-one"},
        headers=[
            (b"origin", b"http://127.0.0.1:5173"),
            (b"x-csrf-token", b"csrf-session-one"),
        ],
        path="/auth/github/disconnect",
    )
    request.scope["method"] = "POST"
    response = asyncio.run(github_auth.github_disconnect(request))
    result = json.loads(response.body)
    assert result == {"disconnected": True, "remote_revoked": True, "remote_revoke_attempted": True}
    assert store.get_session("session-one") is None
    assert revoked and revoked[0][1] == {"access_token": session["access_token"]}


def test_disconnect_reports_failed_remote_revocation_but_completes_local_logout(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store)
    async def fake_access_token(_store, _session_id, current_session):
        return current_session, current_session["access_token"]
    def failed_revoke(*_args, **_kwargs):
        raise github_auth.GitHubAuthError("remote unavailable")
    monkeypatch.setattr(github_auth, "_access_token_for_session", fake_access_token)
    monkeypatch.setattr(github_auth, "_github_request", failed_revoke)
    request = make_request(cookies={github_auth.SESSION_COOKIE: "session-one"}, headers=[
        (b"origin", b"http://127.0.0.1:5173"), (b"x-csrf-token", b"csrf-session-one")
    ], path="/auth/github/disconnect")
    request.scope["method"] = "POST"
    response = asyncio.run(github_auth.github_disconnect(request))
    assert json.loads(response.body) == {"disconnected": True, "remote_revoked": False,
                                         "remote_revoke_attempted": True}
    assert store.get_session("session-one") is None


def test_disconnect_identifies_when_remote_revocation_is_skipped_for_another_session(monkeypatch, tmp_path):
    store = configure_github(monkeypatch, tmp_path)
    add_session(store, session_id="session-one", user_id="101")
    add_session(store, session_id="session-two", user_id="101")
    def unexpected_remote_call(*_args, **_kwargs):
        raise AssertionError("Remote revocation should be skipped while another session is active")
    monkeypatch.setattr(github_auth, "_github_request", unexpected_remote_call)
    request = make_request(cookies={github_auth.SESSION_COOKIE: "session-one"}, headers=[
        (b"origin", b"http://127.0.0.1:5173"), (b"x-csrf-token", b"csrf-session-one")
    ], path="/auth/github/disconnect")
    request.scope["method"] = "POST"
    response = asyncio.run(github_auth.github_disconnect(request))
    assert json.loads(response.body) == {"disconnected": True, "remote_revoked": False,
                                         "remote_revoke_attempted": False}
    assert store.get_session("session-one") is None
    assert store.get_session("session-two") is not None
