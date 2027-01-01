

\# Autonomous AI Software Engineer



An AI-powered software engineering assistant designed to help developers understand codebases, analyze coding issues, generate code changes, run tests, and prepare GitHub pull requests.



\## Project Overview



Software developers spend significant time understanding unfamiliar repositories, identifying bugs, implementing fixes, and testing code.



This project aims to automate parts of the software development workflow using AI, repository analysis, automated testing, and GitHub integration.



\## Planned Features



\- GitHub repository integration

\- Automated repository analysis

\- AI-powered issue understanding

\- Implementation plan generation

\- AI code generation

\- Code diff review

\- Automated test execution

\- AI-based error analysis

\- Git branch and commit automation

\- GitHub pull request creation

\- Task progress dashboard



\## Technology Stack



| Component | Technology |

|---|---|

| Frontend | React |

| Backend | Python, FastAPI |

| Database | PostgreSQL |

| AI | Large Language Model API |

| Version Control | Git, GitHub |

| Testing | Pytest |

| Deployment | Docker |



\## Project Status



Active development (P0 stabilization, P1 AI service layer, P2 modular frontend integration, and P3 GitHub branch/commit/push/PR workflows complete; P4 remaining).

Verified foundation includes:
- Centralized lazy Gemini AI client (`backend/ai_client.py`) with configurable `GEMINI_MODEL`, timeout, and retry settings; GitHub-only routes start without `GEMINI_API_KEY`
- Structured JSON code review integrated with canonical `findings` and deterministic backend Project Health scoring
- Safe preview-first documentation generator (`POST /generate-documentation-preview`, `POST /apply-documentation`, `POST /rollback-documentation`) with backups and SHA-256 verification
- Hardened GitHub workflows: fenced `auth_operation_lock`, owner-scoped code-change listing (`GET /auth/github/issue-code-changes`), hash-verified manual rollback (`POST /auth/github/issue-code-changes/{id}/rollback`), non-default branch creation, no-force-push commit/push of approved files only, and duplicate-safe PR creation/inspection (**no auto-merge**)
- FastAPI backend (51 OpenAPI paths / 56 HTTP operations) with async-safe `asyncio.to_thread` wrappers
- Modular React + Vite dashboard with Unified Findings filtering, GitHub Repository Analysis, Saved Issue Plans, Branch/Commit/Push/PR UI, Preview-First Docs, real Optimization Cancel, Repair Verification/Rollback cards, and Repositories/Tasks/Settings pages
- Automated pytest suite scoped via `pytest.ini` (`pytest -q`)

See `GITHUB_AUTH_STAGE1.md` and `STAGE1_SECURITY_AUDIT.md` for authentication setup, required GitHub App permissions, and security audit notes.



\## Development Roadmap



1\. Project foundation

2\. GitHub integration

3\. Repository analysis

4\. AI issue planning

5\. Code generation

6\. Automated testing

7\. Git and pull request automation

8\. Dashboard development

9\. Security and deployment



\## Safety



Generated code will be reviewed by the user and executed in an isolated environment.



The system will not automatically merge pull requests.



\## Author



Nikhil



\## License



To be decided.



