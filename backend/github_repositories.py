"""Backend-only, read-only GitHub REST API client for repository integration."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from . import github_auth
from .auth_store import AuthStoreError


GITHUB_API_ROOT = "https://api.github.com"
GITHUB_API_HOST = "api.github.com"
REQUEST_TIMEOUT_SECONDS = 10
MAX_REQUEST_TIMEOUT_SECONDS = 60
MAX_PAGE_SIZE = 100
MAX_PAGINATION_PAGES = 20
DEFAULT_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
try:
    MAX_RESPONSE_BYTES = int(os.getenv("GITHUB_API_MAX_RESPONSE_BYTES", str(DEFAULT_MAX_RESPONSE_BYTES)))
except (TypeError, ValueError):
    MAX_RESPONSE_BYTES = DEFAULT_MAX_RESPONSE_BYTES
if not 1024 <= MAX_RESPONSE_BYTES <= 32 * 1024 * 1024:
    MAX_RESPONSE_BYTES = DEFAULT_MAX_RESPONSE_BYTES

router = APIRouter(prefix="/auth/github", tags=["GitHub Repositories"])


async def no_store_repository_list(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/auth/github/repositories":
        response.headers["Cache-Control"] = "no-store"
    return response


async def no_store_repository_selection(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/auth/github/selected-repository":
        response.headers["Cache-Control"] = "no-store"
    return response


class RepositorySelectionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repository_id: StrictInt = Field(gt=0, le=9_223_372_036_854_775_807)


_ERROR_MESSAGES = {
    "unauthorized": "GitHub rejected the authorization. Reconnect the GitHub account.",
    "forbidden": "GitHub denied access to this resource.",
    "not_found": "The GitHub resource was not found or is not accessible.",
    "validation_failed": "GitHub rejected the request parameters.",
    "rate_limited": "GitHub rate limits were reached. Try again later.",
    "redirect_rejected": "GitHub API redirects are not allowed.",
    "server_error": "GitHub returned a server error.",
    "http_error": "The GitHub API request failed.",
    "timeout": "The GitHub API request timed out.",
    "network_error": "GitHub could not be reached.",
    "malformed_json": "GitHub returned malformed JSON.",
    "unexpected_response": "GitHub returned an unexpected response.",
    "invalid_url": "The GitHub API URL is invalid or not allowed.",
    "invalid_page_size": "Page size must be an integer from 1 to 100.",
    "invalid_pagination_limit": "Pagination limit must be from 1 to 20 pages.",
    "invalid_pagination_link": "GitHub returned an invalid pagination link.",
    "pagination_limit": "The GitHub response exceeded the pagination limit.",
    "response_too_large": "The GitHub response exceeded the allowed size.",
}


class GitHubAPIError(RuntimeError):
    """Sanitized GitHub API error; never retains the response body or token."""

    def __init__(
        self,
        code: str,
        *,
        status_code: int | None = None,
        retry_after: int | None = None,
        rate_limit_reset: int | None = None,
    ) -> None:
        self.code = code
        self.status_code = status_code
        self.retry_after = retry_after
        self.rate_limit_reset = rate_limit_reset
        super().__init__(_ERROR_MESSAGES.get(code, _ERROR_MESSAGES["http_error"]))


@dataclass(frozen=True)
class GitHubAPIResponse:
    """Parsed response metadata and payload, held on the backend only."""

    status_code: int
    data: dict[str, Any] | list[Any]
    headers: dict[str, str]

    def header(self, name: str) -> str | None:
        wanted = name.casefold()
        return next(
            (value for key, value in self.headers.items() if key.casefold() == wanted),
            None,
        )

    @property
    def has_next_page(self) -> bool:
        return _next_page_url(self.header("Link")) is not None


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        # Never forward a bearer credential to a redirect target.
        return None


def _open_url(request: urllib.request.Request, *, timeout: float):
    opener = urllib.request.build_opener(_RejectRedirectHandler)
    return opener.open(request, timeout=timeout)


def validate_github_api_url(url: str) -> str:
    """Require an absolute HTTPS URL on the canonical GitHub API host."""
    if not isinstance(url, str) or not url or any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise GitHubAPIError("invalid_url")
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except (TypeError, ValueError):
        raise GitHubAPIError("invalid_url") from None
    if (
        parsed.scheme != "https"
        or parsed.hostname != GITHUB_API_HOST
        or (port is not None and port != 443)
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path.startswith("/")
        or parsed.fragment
    ):
        raise GitHubAPIError("invalid_url")
    return url


def _validate_page_size(per_page: int) -> int:
    if isinstance(per_page, bool) or not isinstance(per_page, int) or not 1 <= per_page <= MAX_PAGE_SIZE:
        raise GitHubAPIError("invalid_page_size")
    return per_page


def _validate_url_page_size(url: str) -> None:
    try:
        values = [
            value
            for key, value in urllib.parse.parse_qsl(
                urllib.parse.urlsplit(url).query, keep_blank_values=True
            )
            if key.casefold() == "per_page"
        ]
    except (TypeError, ValueError):
        raise GitHubAPIError("invalid_page_size") from None
    if len(values) > 1:
        raise GitHubAPIError("invalid_page_size")
    if values:
        value = values[0]
        if not value.isascii() or not value.isdigit() or len(value) > 3:
            raise GitHubAPIError("invalid_page_size")
        _validate_page_size(int(value))


def _with_page_size(url: str, per_page: int) -> str:
    validated_url = validate_github_api_url(url)
    _validate_url_page_size(validated_url)
    parts = urllib.parse.urlsplit(validated_url)
    query = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() != "per_page"
    ]
    query.append(("per_page", str(per_page)))
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), "")
    )


def _header(headers: dict[str, str], name: str) -> str | None:
    wanted = name.casefold()
    return next((value for key, value in headers.items() if key.casefold() == wanted), None)


def _safe_integer_header(headers: dict[str, str], name: str) -> int | None:
    value = _header(headers, name)
    if value is None or not value.isascii() or not value.isdigit():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _copy_headers(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    try:
        copied = {str(key): str(value) for key, value in headers.items()}
    except (AttributeError, TypeError, ValueError):
        copied = None
    if copied is None:
        raise GitHubAPIError("unexpected_response")
    return copied


def _http_error(
    status_code: int,
    headers: dict[str, str],
) -> GitHubAPIError:
    retry_after = _safe_integer_header(headers, "Retry-After")
    rate_limit_reset = _safe_integer_header(headers, "X-RateLimit-Reset")
    remaining = _header(headers, "X-RateLimit-Remaining")
    if 300 <= status_code < 400:
        code = "redirect_rejected"
    elif status_code == 401:
        code = "unauthorized"
    elif status_code == 403:
        code = "rate_limited" if retry_after is not None or remaining == "0" else "forbidden"
    elif status_code == 404:
        code = "not_found"
    elif status_code == 422:
        code = "validation_failed"
    elif status_code == 429:
        code = "rate_limited"
    elif status_code >= 500:
        code = "server_error"
    else:
        code = "http_error"
    return GitHubAPIError(
        code,
        status_code=status_code,
        retry_after=retry_after,
        rate_limit_reset=rate_limit_reset,
    )


def _read_response(response: Any) -> GitHubAPIResponse | GitHubAPIError:
    try:
        status_code = getattr(response, "status", None)
        if status_code is None:
            status_code = response.getcode()
        headers = _copy_headers(getattr(response, "headers", None))
        length_header = _header(headers, "Content-Length")
        declared_length = None
        if length_header is not None and length_header.isascii() and length_header.isdigit():
            declared_length = int(length_header)
            if declared_length > MAX_RESPONSE_BYTES:
                return GitHubAPIError("response_too_large", status_code=status_code)
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = response.read(min(64 * 1024, MAX_RESPONSE_BYTES + 1 - total))
            if not chunk:
                break
            if not isinstance(chunk, (bytes, bytearray)):
                return GitHubAPIError("unexpected_response")
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                return GitHubAPIError("response_too_large", status_code=status_code)
            chunks.append(bytes(chunk))
        if declared_length is not None and total != declared_length:
            return GitHubAPIError("unexpected_response", status_code=status_code)
        raw_body = b"".join(chunks)
    except (socket.timeout, TimeoutError):
        return GitHubAPIError("timeout")
    except Exception:
        return GitHubAPIError("unexpected_response")

    if type(status_code) is not int:
        return GitHubAPIError("unexpected_response")
    if not 200 <= status_code < 300:
        return _http_error(status_code, headers)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (AttributeError, UnicodeDecodeError, json.JSONDecodeError):
        return GitHubAPIError("malformed_json", status_code=status_code)
    if not isinstance(payload, (dict, list)):
        return GitHubAPIError("unexpected_response", status_code=status_code)
    return GitHubAPIResponse(status_code, payload, headers)


def _open_without_error_context(
    request: urllib.request.Request, timeout: float
) -> Any | GitHubAPIError:
    try:
        return _open_url(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        try:
            headers = _copy_headers(error.headers)
            status_code = error.code
        finally:
            error.close()
        return _http_error(status_code, headers)
    except (socket.timeout, TimeoutError):
        return GitHubAPIError("timeout")
    except urllib.error.URLError as error:
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            return GitHubAPIError("timeout")
        return GitHubAPIError("network_error")
    except OSError:
        return GitHubAPIError("network_error")


def _perform_get(url: str, access_token: str, timeout: float) -> GitHubAPIResponse:
    validate_github_api_url(url)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access_token}",
            "User-Agent": "DevPilot-AI",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    response = _open_without_error_context(request, timeout)
    if isinstance(response, GitHubAPIError):
        raise response
    try:
        with response:
            parsed = _read_response(response)
    except (OSError, socket.timeout, TimeoutError):
        parsed = GitHubAPIError("network_error")
    if isinstance(parsed, GitHubAPIError):
        raise parsed
    return parsed


def _perform_request_json(
    method: str,
    url: str,
    access_token: str,
    timeout: float,
    payload: dict[str, Any] | None = None,
) -> GitHubAPIResponse:
    if method not in {"POST", "PATCH"}:
        raise GitHubAPIError("validation_failed")
    validate_github_api_url(url)
    # Hard safety invariant: DevPilot must NEVER call GitHub's PR merge endpoint.
    parsed_path = urllib.parse.urlsplit(url).path.rstrip("/")
    if re.search(r"/pulls/\d+/merge$", parsed_path, re.IGNORECASE):
        raise GitHubAPIError("forbidden")
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "User-Agent": "DevPilot-AI",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    response = _open_without_error_context(request, timeout)
    if isinstance(response, GitHubAPIError):
        raise response
    try:
        with response:
            parsed = _read_response(response)
    except (OSError, socket.timeout, TimeoutError):
        parsed = GitHubAPIError("network_error")
    if isinstance(parsed, GitHubAPIError):
        raise parsed
    return parsed


def _next_page_url(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for match in re.finditer(r"<([^<>]+)>\s*;([^,]*)", link_header):
        relations = re.search(r"(?:^|;)\s*rel\s*=\s*\"?([^;\"]+)", match.group(2), re.IGNORECASE)
        if relations and "next" in relations.group(1).split():
            return validate_github_api_url(match.group(1))
    if re.search(r"\brel\s*=\s*\"?next\b", link_header, re.IGNORECASE):
        raise GitHubAPIError("invalid_pagination_link")
    return None


class GitHubAPIClient:
    """Read-only GitHub REST client bound to one existing browser session."""

    def __init__(
        self,
        access_token: str,
        *,
        github_user_id: str,
        github_login: str,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(access_token, str) or not access_token.strip():
            raise HTTPException(status_code=401, detail="GitHub authorization is unavailable.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= MAX_REQUEST_TIMEOUT_SECONDS:
            raise ValueError("GitHub request timeout is outside the allowed range.")
        self._access_token = access_token
        self.github_user_id = github_user_id
        self.github_login = github_login
        self.timeout = float(timeout)

    @classmethod
    async def from_request(
        cls,
        request: Request,
        *,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> "GitHubAPIClient":
        identity = await github_auth.require_github_session(request)
        session_id = request.cookies.get(github_auth.SESSION_COOKIE)
        if not session_id:
            raise HTTPException(status_code=401, detail="GitHub authentication is required.")

        store = github_auth._store()
        session_result = await github_auth._valid_session(request, store)
        if session_result is None:
            raise HTTPException(status_code=401, detail="GitHub authentication is required.")
        validated_session_id, session = session_result
        if validated_session_id != session_id or session.get("github_user_id") != identity.github_user_id:
            raise HTTPException(status_code=401, detail="GitHub authentication session is invalid.")

        _, access_token = await github_auth._access_token_for_session(
            store, session_id, session
        )
        return cls(
            access_token,
            github_user_id=identity.github_user_id,
            github_login=identity.github_login,
            timeout=timeout,
        )

    async def get(self, url: str) -> GitHubAPIResponse:
        """Perform one safe, authenticated GET and return parsed JSON plus headers."""
        validate_github_api_url(url)
        _validate_url_page_size(url)
        return await asyncio.to_thread(
            _perform_get, url, self._access_token, self.timeout
        )

    async def request_json(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None = None,
    ) -> GitHubAPIResponse:
        """Perform one safe, authenticated POST/PATCH (PR merge endpoints strictly blocked)."""
        validate_github_api_url(url)
        return await asyncio.to_thread(
            _perform_request_json, method, url, self._access_token, self.timeout, payload
        )

    async def paginate(
        self,
        url: str,
        *,
        per_page: int = MAX_PAGE_SIZE,
        max_pages: int = MAX_PAGINATION_PAGES,
    ) -> list[Any]:
        """Collect array pages, following only validated GitHub API next links."""
        _validate_page_size(per_page)
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or not 1 <= max_pages <= MAX_PAGINATION_PAGES
        ):
            raise GitHubAPIError("invalid_pagination_limit")

        page_url = _with_page_size(url, per_page)
        results: list[Any] = []
        for page_number in range(1, max_pages + 1):
            response = await self.get(page_url)
            if not isinstance(response.data, list):
                raise GitHubAPIError(
                    "unexpected_response", status_code=response.status_code
                )
            results.extend(response.data)
            next_url = _next_page_url(response.header("Link"))
            if next_url is None:
                return results
            if page_number == max_pages:
                raise GitHubAPIError("pagination_limit")
            page_url = _with_page_size(next_url, per_page)
        raise GitHubAPIError("pagination_limit")


def _repository_metadata(repository: Any) -> dict[str, Any]:
    if not isinstance(repository, dict):
        raise GitHubAPIError("unexpected_response")

    repository_id = repository.get("id")
    name = repository.get("name")
    full_name = repository.get("full_name")
    private = repository.get("private")
    description = repository.get("description")
    default_branch = repository.get("default_branch")
    updated_at = repository.get("updated_at")
    owner = repository.get("owner")
    owner_login = owner.get("login") if isinstance(owner, dict) else None
    if (
        type(repository_id) is not int
        or repository_id <= 0
        or not isinstance(name, str)
        or not name.strip()
        or not isinstance(full_name, str)
        or not full_name.strip()
        or type(private) is not bool
        or (description is not None and not isinstance(description, str))
        or (default_branch is not None and not isinstance(default_branch, str))
        or not isinstance(updated_at, str)
        or not updated_at.strip()
        or not isinstance(owner_login, str)
        or not owner_login.strip()
    ):
        raise GitHubAPIError("unexpected_response")

    return {
        "id": repository_id,
        "name": name,
        "full_name": full_name,
        "private": private,
        "description": description,
        "default_branch": default_branch,
        "updated_at": updated_at,
        "owner_login": owner_login,
    }


def _repository_error_response(error: GitHubAPIError) -> HTTPException:
    status_by_code = {
        "unauthorized": 401,
        "forbidden": 403,
        "not_found": 404,
        "rate_limited": 429,
    }
    headers = {}
    if error.code == "rate_limited" and error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return HTTPException(
        status_code=status_by_code.get(error.code, 502),
        detail=str(error),
        headers=headers or None,
    )


@router.get("/repositories")
async def list_github_repositories(
    request: Request,
    response: Response,
    page: int = Query(default=1, ge=1, le=2_147_483_647),
    per_page: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(
        github_auth.require_github_session
    ),
) -> dict[str, Any]:
    """List one authenticated user's accessible repositories, with safe metadata only."""
    response.headers["Cache-Control"] = "no-store"
    query = urllib.parse.urlencode({"page": page, "per_page": per_page})
    url = f"{GITHUB_API_ROOT}/user/repos?{query}"
    try:
        client = await GitHubAPIClient.from_request(request)
        if client.github_user_id != authenticated.github_user_id:
            raise HTTPException(
                status_code=401,
                detail="GitHub authentication session is invalid.",
                headers={"Cache-Control": "no-store"},
            )
        upstream = await client.get(url)
        if not isinstance(upstream.data, list):
            raise GitHubAPIError("unexpected_response", status_code=upstream.status_code)
        repositories = [_repository_metadata(item) for item in upstream.data]
        has_next_page = upstream.has_next_page
    except GitHubAPIError as error:
        failure = _repository_error_response(error)
        failure.headers = {**(failure.headers or {}), "Cache-Control": "no-store"}
        raise failure from None
    except HTTPException as error:
        error.headers = {**(error.headers or {}), "Cache-Control": "no-store"}
        raise

    return {
        "repositories": repositories,
        "page": page,
        "per_page": per_page,
        "has_next_page": has_next_page,
    }


async def _require_selection_origin_and_csrf(
    request: Request,
    authenticated: github_auth.AuthenticatedGitHubSession,
) -> None:
    origin = request.headers.get("origin", "")
    expected_origin = github_auth._frontend_origin()
    if not origin or not hmac.compare_digest(origin.rstrip("/"), expected_origin):
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")

    csrf_token = request.headers.get("x-csrf-token", "")
    session_id = request.cookies.get(github_auth.SESSION_COOKIE)
    if not csrf_token or not session_id:
        raise HTTPException(status_code=403, detail="CSRF validation failed.")
    store = github_auth._store()
    try:
        session_result = await github_auth._valid_session(request, store)
    except AuthStoreError:
        raise HTTPException(
            status_code=401, detail="GitHub authentication session is invalid."
        ) from None
    if session_result is None:
        raise HTTPException(status_code=401, detail="GitHub authentication is required.")
    validated_session_id, session = session_result
    if (
        validated_session_id != session_id
        or session.get("github_user_id") != authenticated.github_user_id
        or not hmac.compare_digest(
            github_auth._hash(csrf_token), session.get("csrf_hash", "")
        )
    ):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")


def _selection_error(error: GitHubAPIError) -> HTTPException:
    failure = _repository_error_response(error)
    failure.headers = {**(failure.headers or {}), "Cache-Control": "no-store"}
    return failure


def _selection_storage_error() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="GitHub repository selection storage is unavailable.",
        headers={"Cache-Control": "no-store"},
    )


@router.put("/selected-repository")
async def save_selected_github_repository(
    payload: RepositorySelectionRequest,
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(
        github_auth.require_github_session
    ),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    await _require_selection_origin_and_csrf(request, authenticated)
    try:
        client = await GitHubAPIClient.from_request(request)
        if client.github_user_id != authenticated.github_user_id:
            raise HTTPException(
                status_code=401,
                detail="GitHub authentication session is invalid.",
                headers={"Cache-Control": "no-store"},
            )
        upstream = await client.get(
            f"{GITHUB_API_ROOT}/repositories/{payload.repository_id}"
        )
        metadata = _repository_metadata(upstream.data)
        if metadata["id"] != payload.repository_id:
            raise GitHubAPIError("unexpected_response", status_code=upstream.status_code)
        selection = {
            "repository_id": metadata["id"],
            "repository_name": metadata["name"],
            "full_repository_name": metadata["full_name"],
            "owner_login": metadata["owner_login"],
            "is_private": metadata["private"],
            "default_branch": metadata["default_branch"],
        }
        store = github_auth._store()
        store.save_github_repository_selection(
            authenticated.github_user_id,
            **selection,
        )
        saved_selection = store.get_github_repository_selection(
            authenticated.github_user_id
        )
        if saved_selection is None:
            raise AuthStoreError("GitHub repository selection could not be retrieved.")
    except GitHubAPIError as error:
        raise _selection_error(error) from None
    except HTTPException as error:
        error.headers = {**(error.headers or {}), "Cache-Control": "no-store"}
        raise
    except AuthStoreError:
        raise _selection_storage_error() from None

    return saved_selection


@router.get("/selected-repository")
async def get_selected_github_repository(
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(
        github_auth.require_github_session
    ),
) -> dict[str, Any] | None:
    response.headers["Cache-Control"] = "no-store"
    try:
        selection = github_auth._store().get_github_repository_selection(
            authenticated.github_user_id
        )
    except AuthStoreError:
        raise _selection_storage_error() from None
    return selection


@router.delete("/selected-repository")
async def delete_selected_github_repository(
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(
        github_auth.require_github_session
    ),
) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    await _require_selection_origin_and_csrf(request, authenticated)
    try:
        github_auth._store().delete_github_repository_selection(
            authenticated.github_user_id
        )
    except AuthStoreError:
        raise _selection_storage_error() from None
    return {"deleted": True}
