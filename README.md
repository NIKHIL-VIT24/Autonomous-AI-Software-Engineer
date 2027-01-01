# DevPilot AI — Autonomous AI Software Engineer

An approval-gated, AI-powered software engineering platform that analyzes codebases, plans tasks, generates/modifies code, runs automated tests, performs security and dependency analysis, repairs failures with backups/rollback, and prepares GitHub branches, commits, and pull requests (**never auto-merging PRs**).

## Project Status

**Original 60-Day Roadmap Complete (P0 → P4 implemented and verified with automated mocked tests).**

> **Important honesty note:** All Gemini and GitHub workflow tests run with mocked APIs (no live GitHub App credentials are configured in this workspace's `.env`, and Docker is not installed on this host). See [Remaining Limitations](#remaining-limitations) below.

## Key Features

- **Autonomous End-to-End Orchestrator (`backend/orchestrator.py`)**
  Approval-gated state machine: `Task → Plan → (Approve) → Tests/Review/Security/Deps → [If tests fail] Repair Preview → (Approve) → Apply & Verify → Ready for GitHub PR`.
- **Centralized Gemini AI Service (`backend/ai_client.py`)**
  Lazy, thread-safe client initialization with configurable `GEMINI_MODEL`, `GEMINI_TIMEOUT_MS`, and `GEMINI_RETRY_ATTEMPTS`. GitHub-only routes start cleanly without `GEMINI_API_KEY`.
- **Code Intelligence & Canonical Findings (`backend/findings.py`)**
  - **Structured Code Review (`code_review.py`):** Evidence-verified JSON review with numeric score + canonical findings.
  - **AST + JS/TS Security Scanner (`security_scanner.py`):** Python AST analysis (confirmed vs unconfirmed) + JavaScript/TypeScript checks with relative paths.
  - **Multi-Manifest Dependency Analyzer (`dependency_analyzer.py`):** `requirements.txt`, `pyproject.toml`, and `package.json` with PyPI/npm/OSV checks and severity mapping (never auto-upgrades).
  - **Hardened Code Optimizer (`code_optimizer.py`):** Nested-path multi-file previews persisted on disk, SHA-256 verification, backups, rollback, measurable byte/line metrics, and post-apply test verification.
  - **Preview-First Documentation Generator (`documentation_generator.py`):** Side-by-side preview, explicit approval, backup, and rollback for `README.md`.
- **Execution Isolation (`backend/sandbox.py`)**
  Hardened Docker container execution when Docker is installed (`--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`, memory/CPU/PID limits). Explicit host subprocess fallback using `safe_subprocess_env()` (blocks leakage of `GEMINI_API_KEY`, GitHub secrets, and encryption keys) and honestly reports `sandboxed: false`.
- **GitHub Integration (Stages 1–3, Days 13–28, Days 36–42)**
  - GitHub App OAuth with PKCE, encrypted SQLite token storage, CSRF/Origin checks, fenced `auth_operation_lock`, and Windows ACL readback verification.
  - Repository listing/selection, bounded structure/tech/overview analysis, issue analysis with exact-quote evidence, owner-scoped isolated code changes with listing and hash-verified manual rollback.
  - Non-default branch creation, no-force-push commit/push of approved files only (secret-checked), duplicate-safe PR creation, and live PR status inspection (**no merge endpoint exists**).
- **Modular React + Vite Dashboard (`frontend/src/`)**
  Dark navy and orange UI with 13 functional views including Autonomous Workflow, Repositories (with Analysis + Branch/Commit/Push/PR UI), Tasks (session log + saved issue plans), Unified Findings filtering, Preview-First Docs, Repair Verification/Rollback cards, and Settings (`/ai/status` + `/ready` isolation state).

## Quick Start

```powershell
# 1. Configure environment (never commit .env)
Copy-Item .env.example .env

# 2. Start FastAPI backend
.\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload

# 3. Start React frontend
cd frontend
npm.cmd run dev
```

For Docker Compose, production startup, GitHub App permissions, and SQLite backup/recovery, see [DEPLOYMENT.md](DEPLOYMENT.md) and [GITHUB_AUTH_STAGE1.md](GITHUB_AUTH_STAGE1.md).

## Running Automated Checks

```powershell
# Backend test suite (scoped via pytest.ini)
.\.venv\Scripts\python.exe -m pytest -q

# Backend syntax check
.\.venv\Scripts\python.exe -m compileall -q backend

# Frontend production build & lint
cd frontend
npm.cmd run build
npm.cmd run lint
```

## Remaining Limitations

- **Live GitHub & Gemini E2E:** Requires populating `GITHUB_APP_*` and `GITHUB_TOKEN_ENCRYPTION_KEY` in local `.env` for live GitHub verification.
- **Docker Sandbox:** Not live-tested on this host because Docker is not installed; runtime defaults to explicit `subprocess_fallback` (`sandboxed: false`).
- **Single-User Local Mode:** Local generated-project endpoints do not enforce multi-user ownership checks; deploy behind single-user controls until multi-tenant isolation is added.
- **Historical Example Project Collision:** `dependency_test_project_a1b2c3d4` and `repair_test_a1b2c3d4` share historical ID `a1b2c3d4` (preserved untouched per handover constraint).
- **Database:** SQLite (`backend/auth_data/auth.sqlite3`) + flat-file JSON artifacts rather than PostgreSQL.

## Author

Nikhil
