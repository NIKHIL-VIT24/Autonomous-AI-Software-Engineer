"""GitHub App user authorization and opaque browser sessions."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from .auth_store import AuthStore, AuthStoreError


router = APIRouter(prefix="/auth/github", tags=["GitHub Authentication"])

STATE_COOKIE = "devpilot_oauth_state"
SESSION_COOKIE = "devpilot_session"
STATE_TTL_SECONDS = 600
SESSION_TTL_SECONDS = 12 * 60 * 60
TOKEN_REFRESH_MARGIN_SECONDS = 120
REFRESH_WAIT_SECONDS = 5
LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SECONDS = 600
GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_URL = "https://api.github.com"


class GitHubAuthError(RuntimeError):
    """A remote GitHub authentication operation failed."""


class ReauthorizationRequired(GitHubAuthError):
    """GitHub token rotation was incomplete or no longer valid."""


def redact_callback_query_scope(scope: dict[str, Any]) -> None:
    """Move OAuth callback parameters out of the query field used by access logs."""
    if scope.get("path") == "/auth/github/callback" and scope.get("query_string"):
        scope["github_oauth_query_string"] = scope["query_string"]
        scope["query_string"] = b""


def _frontend_origin() -> str:
    origin = os.getenv("DEV_PILOT_FRONTEND_ORIGIN", "http://127.0.0.1:5173").rstrip("/")
    parsed = urlparse(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(status_code=503, detail="The configured frontend origin is invalid.")
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(status_code=503, detail="HTTPS is required outside local development.")
    return origin


def _configuration() -> dict[str, str]:
    client_id = os.getenv("GITHUB_APP_CLIENT_ID", "").strip()
    client_secret = os.getenv("GITHUB_APP_CLIENT_SECRET", "").strip()
    callback_url = os.getenv("GITHUB_APP_CALLBACK_URL", "").strip()
    encryption_key = os.getenv("GITHUB_TOKEN_ENCRYPTION_KEY", "").strip()
    frontend_origin = _frontend_origin()
    parsed_callback = urlparse(callback_url)
    if not client_id or not client_secret or not encryption_key or not callback_url:
        raise HTTPException(
            status_code=503,
            detail="GitHub authentication is not configured on the backend.",
        )
    if (
        parsed_callback.scheme not in {"http", "https"}
        or not parsed_callback.netloc
        or parsed_callback.query
        or parsed_callback.fragment
        or parsed_callback.username
        or parsed_callback.password
    ):
        raise HTTPException(status_code=503, detail="The GitHub callback URL is invalid.")
    if parsed_callback.scheme != "https" and parsed_callback.hostname not in {
        "localhost", "127.0.0.1", "::1"
    }:
        raise HTTPException(status_code=503, detail="HTTPS is required for the GitHub callback.")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "callback_url": callback_url,
        "encryption_key": encryption_key,
        "frontend_origin": frontend_origin,
        "cookie_secure": "true" if parsed_callback.scheme == "https" else "false",
    }


def _store() -> AuthStore:
    config = _configuration()
    try:
        return AuthStore(
            os.getenv("DEV_PILOT_AUTH_DB_PATH"),
            config["encryption_key"],
        )
    except AuthStoreError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge.rstrip(b"=").decode("ascii")


def _set_session_cookie(response: Response, value: str, max_age: int) -> None:
    config = _configuration()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=value,
        max_age=max_age,
        httponly=True,
        secure=config["cookie_secure"] == "true",
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    config = _configuration()
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        secure=config["cookie_secure"] == "true",
        samesite="lax",
        path="/",
    )


def _clear_state_cookie(response: Response) -> None:
    config = _configuration()
    response.delete_cookie(
        key=STATE_COOKIE,
        httponly=True,
        secure=config["cookie_secure"] == "true",
        samesite="lax",
        path="/auth/github/callback",
    )


def _no_store(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _github_request(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    allow_empty: bool = False,
) -> dict[str, Any] | None:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request_headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "DevPilot-AI",
    }
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})
    request = urllib.request.Request(
        url,
        data=body,
        headers=request_headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as result:
            raw = result.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise GitHubAuthError("GitHub could not be reached.") from error
    if not raw and allow_empty:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GitHubAuthError("GitHub returned an invalid response.") from error
    if not isinstance(data, dict):
        raise GitHubAuthError("GitHub returned an invalid response.")
    return data


def _exchange_code(code: str, verifier: str, config: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(
        {
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "code": code,
            "redirect_uri": config["callback_url"],
            "code_verifier": verifier,
        }
    ).encode("ascii")
    request = urllib.request.Request(
        GITHUB_TOKEN_URL,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "DevPilot-AI",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as result:
            response = json.loads(result.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GitHubAuthError("GitHub token exchange failed.") from error
    if not isinstance(response, dict) or response.get("error"):
        raise GitHubAuthError("GitHub did not authorize the account.")
    return response


def _refresh_access_token(refresh_token: str, config: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(
        {
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    ).encode("ascii")
    request = urllib.request.Request(
        GITHUB_TOKEN_URL,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "DevPilot-AI",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as result:
            response = json.loads(result.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GitHubAuthError("GitHub token refresh failed.") from error
    if not isinstance(response, dict) or response.get("error"):
        raise GitHubAuthError("GitHub token refresh failed.")
    return response


def _token_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


def _expiry(response: dict[str, Any], field: str, now: int) -> int:
    value = response.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit():
        raise GitHubAuthError("GitHub returned invalid token expiry data.")
    try:
        seconds = int(value)
    except (TypeError, ValueError) as error:
        raise GitHubAuthError("GitHub returned invalid token expiry data.") from error
    if seconds <= 0:
        raise GitHubAuthError("GitHub returned invalid token expiry data.")
    return now + seconds


def _valid_expiry_timestamp(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


async def _valid_session(request: Request, store: AuthStore) -> tuple[str, dict[str, Any]] | None:
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id:
        return None
    session = store.get_session(session_id)
    if session is None:
        return None
    return session_id, session


@dataclass(frozen=True)
class AuthenticatedGitHubSession:
    """Validated server-side GitHub identity without OAuth credentials."""

    github_user_id: str
    github_login: str


async def require_github_session(request: Request) -> AuthenticatedGitHubSession:
    """FastAPI dependency for routes that require an existing GitHub session.

    This checks only local session state. It deliberately does not refresh tokens
    or call GitHub; repository handlers can use their own backend-only token flow.
    """
    if not request.cookies.get(SESSION_COOKIE):
        raise HTTPException(status_code=401, detail="GitHub authentication is required.")

    store = _store()
    try:
        session_result = await _valid_session(request, store)
    except AuthStoreError as error:
        raise HTTPException(status_code=401, detail="GitHub authentication session is invalid.") from error
    if session_result is None:
        raise HTTPException(status_code=401, detail="GitHub authentication is required.")

    session_id, session = session_result
    github_user_id = session.get("github_user_id")
    github_login = session.get("github_login")
    access_token = session.get("access_token")
    refresh_token = session.get("refresh_token")
    access_expiration = session.get("access_expires_at")
    refresh_expiration = session.get("refresh_expires_at")
    if (
        not isinstance(github_user_id, str)
        or not github_user_id.isascii()
        or not github_user_id.isdigit()
        or not github_user_id.strip("0")
        or not isinstance(github_login, str)
        or not github_login.strip()
        or not isinstance(access_token, str)
        or not access_token.strip()
        or not isinstance(refresh_token, str)
        or not refresh_token.strip()
        or not _valid_expiry_timestamp(access_expiration)
        or not _valid_expiry_timestamp(refresh_expiration)
        or refresh_expiration <= int(time.time())
    ):
        store.delete_session(session_id)
        raise HTTPException(status_code=401, detail="GitHub authentication session is invalid or expired.")

    return AuthenticatedGitHubSession(
        github_user_id=github_user_id,
        github_login=github_login,
    )


async def _acquire_auth_operation(store: AuthStore) -> str:
    deadline = time.monotonic() + REFRESH_WAIT_SECONDS
    while time.monotonic() < deadline:
        owner_token = store.acquire_auth_operation()
        if owner_token:
            return owner_token
        await asyncio.sleep(0.05)
    raise HTTPException(status_code=503, detail="Another GitHub authentication change is in progress.")


async def _access_token_for_session(
    store: AuthStore, session_id: str, session: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    now = int(time.time())
    expiration = session.get("access_expires_at")
    if not _valid_expiry_timestamp(expiration):
        store.delete_session(session_id)
        raise HTTPException(status_code=401, detail="GitHub authorization must be renewed.")
    refresh_expiration = session.get("refresh_expires_at")
    if not _valid_expiry_timestamp(refresh_expiration):
        store.delete_session(session_id)
        raise HTTPException(status_code=401, detail="GitHub authorization must be renewed.")
    if expiration > now + TOKEN_REFRESH_MARGIN_SECONDS:
        return session, session["access_token"]
    if not session["refresh_token"] or (
        refresh_expiration <= now
    ):
        store.delete_session(session_id)
        raise HTTPException(status_code=401, detail="GitHub authorization has expired; reconnect the account.")

    if not store.acquire_refresh_lock(session["session_hash"], now=now):
        deadline = time.monotonic() + REFRESH_WAIT_SECONDS
        while time.monotonic() < deadline:
            await asyncio.sleep(0.1)
            latest = store.get_session(session_id)
            if latest is None:
                raise HTTPException(status_code=401, detail="The session has expired.")
            if isinstance(latest["access_expires_at"], int) and latest["access_expires_at"] > int(time.time()) + TOKEN_REFRESH_MARGIN_SECONDS:
                return latest, latest["access_token"]
        raise HTTPException(status_code=503, detail="GitHub token refresh is already in progress.")

    try:
        latest = store.get_session(session_id)
        if latest is None:
            raise HTTPException(status_code=401, detail="The session has expired.")
        latest_access_expiration = latest.get("access_expires_at")
        latest_refresh_expiration = latest.get("refresh_expires_at")
        if (not _valid_expiry_timestamp(latest_access_expiration)
                or not _valid_expiry_timestamp(latest_refresh_expiration)):
            store.delete_session(session_id)
            raise HTTPException(status_code=401, detail="GitHub authorization must be renewed.")
        if latest_access_expiration > int(time.time()) + TOKEN_REFRESH_MARGIN_SECONDS:
            return latest, latest["access_token"]
        if (not isinstance(latest.get("refresh_token"), str)
                or not latest["refresh_token"].strip()
                or latest_refresh_expiration <= int(time.time())):
            store.delete_session(session_id)
            raise HTTPException(status_code=401, detail="GitHub authorization has expired; reconnect the account.")
        config = _configuration()
        refreshed = await asyncio.to_thread(
            _refresh_access_token, latest["refresh_token"], config
        )
        if (not refreshed or refreshed.get("error")
                or not isinstance(refreshed.get("access_token"), str) or not refreshed["access_token"].strip()
                or not isinstance(refreshed.get("refresh_token"), str) or not refreshed["refresh_token"].strip()):
            store.delete_session(session_id)
            raise ReauthorizationRequired("GitHub token rotation was incomplete.")
        refreshed_at = int(time.time())
        try:
            access_expires_at = _expiry(refreshed, "expires_in", refreshed_at)
            refresh_expires_at = _expiry(refreshed, "refresh_token_expires_in", refreshed_at)
        except GitHubAuthError as error:
            store.delete_session(session_id)
            raise ReauthorizationRequired("GitHub token rotation data was incomplete.") from error
        new_refresh_token = refreshed["refresh_token"]
        store.update_tokens(
            latest["session_hash"],
            access_token=refreshed["access_token"],
            refresh_token=new_refresh_token,
            access_expires_at=access_expires_at,
            refresh_expires_at=refresh_expires_at,
        )
        updated = store.get_session(session_id)
        if updated is None:
            raise HTTPException(status_code=401, detail="The session has expired.")
        return updated, updated["access_token"]
    except HTTPException:
        raise
    except ReauthorizationRequired as error:
        raise HTTPException(status_code=401, detail="GitHub authorization must be renewed; reconnect the account.") from error
    except GitHubAuthError as error:
        raise HTTPException(status_code=502, detail="GitHub token refresh failed; reconnect the account if needed.") from error
    finally:
        store.release_refresh_lock(session["session_hash"])


@router.get("/login")
async def github_login(request: Request):
    config = _configuration()
    store = _store()
    client_identifier = request.client.host if request.client else "unknown"
    if not store.record_login_attempt(client_identifier, limit=LOGIN_RATE_LIMIT,
                                      window_seconds=LOGIN_RATE_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Too many GitHub login attempts. Try again later.")
    store.cleanup_expired()
    state = secrets.token_urlsafe(32)
    verifier, challenge = _pkce_pair()
    store.create_oauth_state(state, verifier, ttl=STATE_TTL_SECONDS)
    query = urllib.parse.urlencode(
        {
            "client_id": config["client_id"],
            "redirect_uri": config["callback_url"],
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": "offline_access",
        }
    )
    redirect = RedirectResponse(f"{GITHUB_AUTHORIZE_URL}?{query}", status_code=302)
    redirect.set_cookie(
        key=STATE_COOKIE,
        value=state,
        max_age=STATE_TTL_SECONDS,
        httponly=True,
        secure=config["cookie_secure"] == "true",
        samesite="lax",
        path="/auth/github/callback",
    )
    _no_store(redirect)
    return redirect


@router.get("/callback")
async def github_callback(request: Request):
    raw_query = request.scope.get("github_oauth_query_string", request.scope.get("query_string", b""))
    try:
        query = urllib.parse.parse_qs(raw_query.decode("ascii"), keep_blank_values=True,
                                      strict_parsing=True)
    except (UnicodeDecodeError, ValueError):
        query = {}
    def one(name: str) -> str | None:
        values = query.get(name, [])
        return values[0] if len(values) == 1 else None
    code, state, error = one("code"), one("state"), one("error")
    config = _configuration()
    response = RedirectResponse(config["frontend_origin"], status_code=303)
    _clear_state_cookie(response)
    _no_store(response)

    def callback_error(status_code: int, message: str) -> Response:
        failed = Response(status_code=status_code, content=message)
        _clear_state_cookie(failed)
        _no_store(failed)
        return failed

    cookie_state = request.cookies.get(STATE_COOKIE)
    if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
        return callback_error(400, "GitHub authentication state validation failed.")
    if error or not code:
        return callback_error(400, "GitHub authorization was not completed.")

    store = _store()
    verifier = store.consume_oauth_state(state)
    if verifier is None:
        return callback_error(400, "GitHub authentication state expired or was already used.")

    lock_token = await _acquire_auth_operation(store)
    try:
        token_data = await asyncio.to_thread(_exchange_code, code, verifier, config)
        access_token = token_data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise GitHubAuthError("GitHub did not return an access token.")
        account = await asyncio.to_thread(
            _github_request,
            f"{GITHUB_API_URL}/user",
            headers=_token_headers(access_token),
        )
        if (
            not account
            or isinstance(account.get("id"), bool)
            or not isinstance(account.get("id"), (int, str))
            or not str(account["id"]).strip()
            or not isinstance(account.get("login"), str)
            or not account["login"].strip()
        ):
            raise GitHubAuthError("GitHub did not return a valid account identity.")
        refresh_token = token_data.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise GitHubAuthError("GitHub did not return a refresh token.")

        now = int(time.time())
        session_id = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        access_expires_at = _expiry(token_data, "expires_in", now)
        refresh_expires_at = _expiry(token_data, "refresh_token_expires_in", now)
        if not store.is_auth_operation_owner(lock_token):
            raise HTTPException(status_code=503, detail="Authentication operation lock expired; retry login.")
        store.create_session(
            session_id=session_id,
            csrf_token=csrf_token,
            github_user_id=str(account["id"]),
            github_login=account["login"],
            access_token=access_token,
            refresh_token=refresh_token,
            access_expires_at=access_expires_at,
            refresh_expires_at=refresh_expires_at,
            expires_at=now + SESSION_TTL_SECONDS,
            now=now,
        )
        previous_session = request.cookies.get(SESSION_COOKIE)
        if previous_session:
            store.delete_session(previous_session)
        _set_session_cookie(response, session_id, SESSION_TTL_SECONDS)
        return response
    except (GitHubAuthError, AuthStoreError, HTTPException):
        return callback_error(502, "GitHub authentication could not be completed.")
    finally:
        store.release_auth_operation(lock_token)


@router.get("/status")
async def github_status(request: Request):
    store = _store()
    session_result = await _valid_session(request, store)
    if session_result is None:
        response = JSONResponse({"connected": False})
        _clear_session_cookie(response)
        _no_store(response)
        return response
    session_id, session = session_result
    try:
        session, _ = await _access_token_for_session(store, session_id, session)
    except HTTPException as error:
        if error.status_code == 401:
            store.delete_session(session_id)
            response = JSONResponse({"connected": False})
            _clear_session_cookie(response)
            _no_store(response)
            return response
        raise
    # CSRF tokens are never stored in plaintext; issue a fresh token and rotate its hash.
    csrf_token = secrets.token_urlsafe(32)
    store.rotate_csrf(session["session_hash"], csrf_token)
    response = JSONResponse(
        {
            "connected": True,
            "user": {
                "id": session["github_user_id"],
                "login": session["github_login"],
            },
            "csrf_token": csrf_token,
        }
    )
    _no_store(response)
    return response


@router.post("/disconnect")
async def github_disconnect(request: Request):
    config = _configuration()
    origin = request.headers.get("origin")
    if not origin or not hmac.compare_digest(origin.rstrip("/"), config["frontend_origin"]):
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")
    store = _store()
    session_result = await _valid_session(request, store)
    if session_result is None:
        response = JSONResponse({"disconnected": True})
        _clear_session_cookie(response)
        _no_store(response)
        return response
    session_id, session = session_result
    csrf_token = request.headers.get("x-csrf-token", "")
    if not csrf_token or not hmac.compare_digest(_hash(csrf_token), session["csrf_hash"]):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")

    lock_token = await _acquire_auth_operation(store)
    remote_revoked = False
    try:
        remote_revoke_attempted = store.count_sessions_for_user(session["github_user_id"]) <= 1
        if remote_revoke_attempted:
            try:
                _, access_token = await _access_token_for_session(store, session_id, session)
                credentials = f"{config['client_id']}:{config['client_secret']}".encode("utf-8")
                basic_auth = base64.b64encode(credentials).decode("ascii")
                await asyncio.to_thread(
                    _github_request,
                    f"{GITHUB_API_URL}/applications/{urllib.parse.quote(config['client_id'], safe='')}/grant",
                    method="DELETE",
                    payload={"access_token": access_token},
                    headers={"Authorization": f"Basic {basic_auth}"},
                    allow_empty=True,
                )
                remote_revoked = True
            except (GitHubAuthError, HTTPException):
                remote_revoked = False
        if not store.is_auth_operation_owner(lock_token):
            raise HTTPException(status_code=503, detail="Authentication operation lock expired; retry disconnect.")
        store.delete_session(session_id)
    finally:
        store.release_auth_operation(lock_token)
    response = JSONResponse({"disconnected": True, "remote_revoked": remote_revoked,
                             "remote_revoke_attempted": remote_revoke_attempted})
    _clear_session_cookie(response)
    _no_store(response)
    return response
