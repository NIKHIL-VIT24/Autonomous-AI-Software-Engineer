# DevPilot AI — Deployment & Operations Guide

> **Honest readiness note:** Docker files and production startup commands are provided, but this environment does **not** currently have Docker installed, so container builds and Docker-based sandbox execution have **not** been live-tested. Local project routes also remain single-user/unauthenticated; do **not** expose DevPilot publicly to multiple users without adding per-user ownership and full container isolation.

## 1. Required Environment Variables

Create a local `.env` file (never commit it). See `.env.example` for the template.

| Variable | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | For AI endpoints | Google Gemini API key (lazy-loaded; GitHub-only startup works without it) |
| `GEMINI_MODEL` | Optional | Model override (default: `gemini-3.5-flash-lite`) |
| `GEMINI_TIMEOUT_MS` | Optional | Request timeout in ms (default: `120000`, range `1000–300000`) |
| `GEMINI_RETRY_ATTEMPTS` | Optional | Transient retry count (default: `5`, range `1–10`) |
| `GITHUB_APP_CLIENT_ID` | For live GitHub | GitHub App Client ID |
| `GITHUB_APP_CLIENT_SECRET` | For live GitHub | GitHub App Client Secret |
| `GITHUB_APP_CALLBACK_URL` | For live GitHub | Must match registered callback URL (HTTPS outside local dev) |
| `GITHUB_TOKEN_ENCRYPTION_KEY` | For live GitHub | Fernet key encrypting OAuth tokens in SQLite |
| `DEV_PILOT_FRONTEND_ORIGIN` | Recommended | Exact CORS/CSRF frontend origin (e.g., `http://127.0.0.1:5173`) |
| `DEV_PILOT_AUTH_DB_PATH` | Optional | SQLite path (default: `backend/auth_data/auth.sqlite3`) |
| `DEVPILOT_SANDBOX_MODE` | Optional | `auto` (default), `docker`, or `subprocess` |

## 2. GitHub App Permissions

Configure these repository permissions in your GitHub App settings:
- **Contents:** Read & write (read trees/files, create branches/commits/blobs/trees)
- **Pull requests:** Read & write (create and inspect pull requests)
- **Issues:** Read-only
- **Metadata:** Read-only (automatic)

Never enable auto-merge permissions; DevPilot strictly blocks PR merge calls.

## 3. Startup Commands

### Local Development
```powershell
# Backend
.\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload

# Frontend
cd frontend
npm.cmd run dev
```

### Production (Single Host)
```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1
```
Behind a reverse proxy, add `--proxy-headers --forwarded-allow-ips=<YOUR_PROXY_IP>` (never `*`) and redact callback query strings in upstream proxy logs.

### Docker Compose
```bash
docker compose up --build -d
```

## 4. Health & Readiness Endpoints
- `GET /health` — liveness check (`{"status": "healthy"}`)
- `GET /ready` — readiness check returning storage state, `ai_client.get_status()`, and honest `sandbox.get_isolation_status()`
- `GET /ai/status` — non-secret AI configuration summary

## 5. Execution Isolation & Fallback Behavior
- When Docker is installed and reachable (`DEVPILOT_SANDBOX_MODE=auto` or `docker`), generated project execution uses hardened `docker run` flags (`--network=none`, `--read-only`, `--tmpfs /tmp:size=64m,noexec,nosuid`, `--memory=256m`, `--cpus=0.5`, `--pids-limit=64`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--user 65534:65534`).
- When Docker is unavailable, DevPilot falls back to a host subprocess using `safe_subprocess_env()` (minimal OS allowlist preventing leakage of `GEMINI_API_KEY`, GitHub secrets, and encryption keys).
- **Important:** Host subprocess fallback is **not** a secure sandbox. Responses explicitly return `"sandboxed": false` and `"isolation_mode": "subprocess_fallback"`.

## 6. Persistent Volumes, Backup & Recovery

`docker-compose.yml` mounts dedicated named volumes for all backend state directories (matching `BASE_DIR = /app`):
- `devpilot_auth_data` → `/app/backend/auth_data`
- `devpilot_generated_projects` → `/app/generated_projects`
- `devpilot_repair_backups` → `/app/repair_backups`
- `devpilot_repair_previews` → `/app/repair_previews`
- `devpilot_documentation_backups` → `/app/documentation_backups`
- `devpilot_documentation_previews` → `/app/documentation_previews`
- `devpilot_optimization_backups` → `/app/optimization_backups`
- `devpilot_optimization_previews` → `/app/optimization_previews`
- `devpilot_orchestration_runs` → `/app/orchestration_runs`

Note: If running `DEVPILOT_SANDBOX_MODE=docker` for automated `pytest` execution inside containers, set `DEVPILOT_SANDBOX_IMAGE` to an image that includes `pytest`.

Back up **both** the SQLite database file (while consistent) **and** `GITHUB_TOKEN_ENCRYPTION_KEY`:
```bash
# Consistent online SQLite backup
sqlite3 backend/auth_data/auth.sqlite3 ".backup 'auth.backup.sqlite3'"
```
Losing `GITHUB_TOKEN_ENCRYPTION_KEY` makes encrypted OAuth tokens permanently unreadable. Store backups with restricted OS permissions (Windows ACLs limited to owner/SYSTEM/Administrators or `chmod 600` on Linux).
