# Stage 1 and Stage 1.1 Security Audit

## Scope

Read-only review of the current Git diff, authentication implementation, frontend configuration, tests, and Stage 1 documentation. No files were changed during the audit and no live GitHub or Gemini requests were made. The working tree already contained numerous modified and untracked files; those were left untouched.

## Critical

**No finding.**

## High

### Project APIs remain shared and unauthenticated

**Affected files:** `backend/main.py` (`/projects` and `/projects/{project_id}/files`, around lines 484–504); `GITHUB_AUTH_STAGE1.md`.

The project routes do not enforce GitHub authentication or project ownership. Stage 1 documentation also says project generation and related routes remain shared. A GitHub session therefore does not isolate users' local project data.

This blocks multi-user deployment and enabling repository import/access in a multi-user service. Add per-user project ownership and storage isolation, and authorize every project-related route before enabling either.

## Medium

### Windows ACL setup does not verify the resulting ACL or remove every existing explicit grant

**Affected file:** `backend/auth_store.py`, `_secure_path` (around lines 55–91).

If `icacls` or `whoami` is unavailable, the active SID cannot be obtained, or ACL application fails, initialization raises `AuthStoreError`; it does not silently continue. However, success is determined by the `icacls` exit code. The code does not read back the effective ACL. Also, `/inheritance:r` removes inherited entries, while existing explicit broad grants can remain. Microsoft's [`icacls` reference](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) describes `/inheritance:r` as removing only inherited ACEs.

Token encryption mitigates exposure of token contents from the database alone, but the ACL setup does not prove that an existing database or directory is restricted. Before deployment, verify the resulting ACL and handle pre-existing explicit grants.

### The authentication operation lock is a time-limited lease without ownership or fencing

**Affected files:** `backend/auth_store.py`, `acquire_auth_operation` and `release_auth_operation` (around lines 317–328); `backend/github_auth.py`, `_acquire_auth_operation`, callback, and disconnect (around lines 294, 446, and 553).

The conditional SQLite update serializes normal login callbacks and disconnects. Those handlers hold the lock while exchanging tokens or attempting revocation. But the lease expires after 60 seconds, and release unconditionally clears the lock row. If an operation is suspended long enough for the lease to expire, another operation can acquire it; the first operation can later clear the second operation's lock. This is unlikely during normal local requests, which have 10-second network timeouts, but the lock is not robust against long stalls or pauses.

Use an ownership/fencing token or another lock design that cannot let an expired holder release a newer holder's lock before relying on this in a multi-worker deployment.

### Callback redaction does not cover upstream infrastructure logs

**Affected files:** `backend/main.py`, `redact_github_oauth_callback_query` (around line 79); `backend/github_auth.py`, `redact_callback_query_scope` (around line 48).

The middleware moves the callback query out of `scope["query_string"]` before normal application handling. The auth module contains no logging of the authorization code or state. This should keep them out of standard ASGI access logs that read the scope after the application returns. It cannot redact values already logged by a reverse proxy, load balancer, or hosting platform before the request reaches the app. Configure those systems to omit callback query strings.

## Low

### Rate limiting uses the direct ASGI client address, not a trusted forwarded address

**Affected files:** `backend/github_auth.py`, `github_login` (around line 377); `backend/auth_store.py`, `record_login_attempt` (around line 358).

The code uses `request.client.host`, so it does not trust a caller-supplied `X-Forwarded-For` header and direct clients cannot spoof the address through that header. Behind a reverse proxy, requests may all share the proxy address unless trusted-proxy handling is configured. The fixed-window, per-address limit can then throttle legitimate users together. Configure trusted proxy handling carefully before deployment.

### Some session and ACL properties lack direct tests

**Affected file:** `tests/test_github_auth.py`.

Tests cover expiry rejection, incomplete refresh rotation, transient refresh failure, lock acquisition and handler lock holding, rate-limit storage, query-scope redaction, CSRF/origin rejection, disconnect outcomes, and mocked Windows ACL command behavior. Gaps include explicit assertions for the authenticated session cookie's `HttpOnly`, `SameSite`, `Secure`, and expiry attributes; session rotation invalidating the prior session; actual concurrent endpoint interleavings; and post-application ACL readback. These are test coverage gaps; the corresponding cookie and rotation logic is present in the implementation.

## No finding

### Token expiry and refresh behavior

The callback requires valid positive `expires_in` and `refresh_token_expires_in` values and a nonempty refresh token. Missing or malformed expiry fails authentication. A session with a missing or invalid stored access expiry is deleted and requires reauthorization. Refresh requires replacement access and refresh tokens plus valid expiry fields; it never reuses the old refresh token. Incomplete rotation deletes the session and requires reauthorization, while transient refresh errors preserve the session. This matches GitHub's documented [expiring token behavior](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app) and [refresh-token rotation behavior](https://docs.github.com/en/enterprise-cloud%40latest/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens).

### OAuth, CSRF, cookies, and session isolation

Login creates cryptographically random state and PKCE values. The callback checks the state cookie, consumes one-time server-side state, and exchanges the code on the backend using the verifier. State and session identifiers are stored as hashes; tokens and verifier data are encrypted. Session cookies are opaque, HttpOnly, SameSite=Lax, and Secure when the callback uses HTTPS. Disconnect checks the exact configured origin and a CSRF token. CORS allows credentials only for the configured frontend origin. The frontend uses `VITE_API_URL` with the existing localhost default and includes credentials for status and disconnect requests.

### Disconnect revocation reporting

The response distinguishes local logout from remote revocation, including when revocation was skipped because another session exists. The UI does not claim revocation succeeded when it failed. The backend uses GitHub's documented [`DELETE /applications/{client_id}/grant` endpoint](https://docs.github.com/en/rest/apps/oauth-applications#delete-an-app-authorization); GitHub states this revokes all tokens associated with that app authorization for that user.

## Test coverage and readiness

The test file contains meaningful mocked coverage for the new behavior. The implementation run reported **38 mocked tests passing**; this read-only audit did not rerun them.

**Safe for controlled single-user local testing: Yes, with limits.** Keep the backend bound to loopback, use the configured local frontend origin, protect the environment file and encryption key, and account for the application's existing requirement for `GEMINI_API_KEY` at startup. This is not approval for a multi-user or network-exposed deployment.

### Required before repository access or multi-user deployment

1. Add per-user project ownership and authorization across project routes, and isolate project storage.
2. Make Windows ACL checks verify the effective ACL and remove pre-existing broad explicit grants.
3. Harden the operation lock against lease expiry, using ownership/fencing or an equivalent safe design.
4. Configure trusted proxy handling and upstream callback-log redaction.
5. Add direct tests for session cookie attributes, session rotation, ACL readback, and lock expiry/interleavings.
