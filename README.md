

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



Active development (P0 stabilization, P1 AI service layer, and P2 modular frontend integration complete; P3–P4 remaining).

Verified foundation includes:
- Centralized lazy Gemini AI client (`backend/ai_client.py`) with configurable `GEMINI_MODEL`, timeout, and retry settings; GitHub-only routes start without `GEMINI_API_KEY`
- Structured JSON code review integrated with canonical `findings` and deterministic backend Project Health scoring
- Safe preview-first documentation generator (`POST /generate-documentation-preview`, `POST /apply-documentation`, `POST /rollback-documentation`) with backups and SHA-256 verification
- FastAPI backend (45 OpenAPI paths / 48 HTTP operations, including `/ai/status`) with async-safe `asyncio.to_thread` wrappers for blocking AI, dependency, and pytest operations
- Modular React + Vite dashboard (`components/layout`, `findings`, `github`, `documentation`, `optimization`, `repair`, `pages`, `services/api.js`) featuring Unified Findings filtering, GitHub Repository Analysis, Saved Issue Plans, Preview-First Docs, real Optimization Cancel (`AbortController` + `approved: false`), Repair Verification/Rollback cards, and Repositories/Tasks/Settings pages
- GitHub App OAuth (PKCE, encrypted SQLite storage, CSRF, Windows ACL readback verification), repository listing/selection, repository analysis, AI issue analysis/planning, and isolated local code-change previews (mock-tested; requires local `.env` GitHub App credentials for live use)
- Automated pytest suite scoped via `pytest.ini` (`pytest -q`)

See `GITHUB_AUTH_STAGE1.md` and `STAGE1_SECURITY_AUDIT.md` for authentication setup and security audit notes.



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



