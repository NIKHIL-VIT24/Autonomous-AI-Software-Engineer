# GitHub Authentication: Stage 1

DevPilot uses the GitHub App user authorization-code flow with PKCE. The backend
creates one-time state/verifier records, exchanges codes directly with GitHub,
and stores only hashed opaque session IDs and encrypted OAuth credentials in
SQLite. Browser cookies contain only random session IDs. Access tokens,
refresh tokens, encryption keys, and client secrets are never returned to the
frontend.

Configure the variables shown in `.env.example` in a local ignored `.env` file
or deployment secret manager. Never commit real values. `GITHUB_APP_CALLBACK_URL`
must exactly match the registered GitHub App callback. Use HTTPS outside local
development. The SQLite auth database is stored under `backend/auth_data/` by
default and is ignored by Git.

The auth store associates each server-side session and encrypted token pair
with its GitHub numeric account ID. A request can access only the credentials
stored under the hash of its own opaque session cookie. Token refresh is
serialized through a short SQLite lease so concurrent workers do not reuse a
rotated refresh token concurrently.

On Windows, authentication storage setup requires `icacls`, `whoami`, and
Windows PowerShell (`powershell.exe` or `pwsh`). The backend applies ACLs and
reads them back through PowerShell, failing closed unless the owner and all
access entries are limited to the active account, SYSTEM, and Administrators.
Existing explicit grants to other principals prevent startup until corrected.

GitHub login is limited to 10 attempts per 10-minute window per client address.
The application uses the socket peer address and ignores forwarded-address
headers by default. When running behind a reverse proxy, configure Uvicorn's
proxy-header support with `--proxy-headers --forwarded-allow-ips=10.0.0.10`
(or the equivalent programmatic settings), replacing the example with only
the proxy IPs you control. Do not trust arbitrary forwarded headers or use
`*` for trusted proxies; otherwise callers may forge their apparent address
and bypass the limit. The application callback middleware redacts callback queries from its
ASGI access-log scope; it does not control reverse-proxy or other upstream
logs, which must be configured separately.

## Required security work before multi-user repository access

Existing project-generation, browsing, repair, optimization, and analysis
routes remain unchanged and are not protected by GitHub authentication. Their
project directories are shared and have no user ownership checks. This stage
does not make the rest of DevPilot multi-user safe. Before enabling repository
listing/import or deploying for multiple users, add per-user project ownership,
authorize every project route against that ownership, and isolate project
storage. Do not treat a connected GitHub account as authorization to access
another user's local project data.

The current application initializes Gemini lazily through `backend/ai_client.py`;
`GEMINI_API_KEY` is no longer required during startup for GitHub-only routes.

## Required GitHub App Permissions for P3 Branch, Commit, Push & PR Workflows

Configure the following repository permissions in your GitHub App settings before
live-testing branch creation, commits, pushes, or pull requests:

- **Contents:** Read & write (read repository trees/files; create blobs, trees, commits, and non-default branches)
- **Pull requests:** Read & write (create and inspect pull requests; DevPilot never calls PR merge endpoints)
- **Issues:** Read-only (retrieve issues for planning)
- **Metadata:** Read-only (automatic)

Never grant auto-merge permissions to DevPilot; pull request merging must remain manual.
