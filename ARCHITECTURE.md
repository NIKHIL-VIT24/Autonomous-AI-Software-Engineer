

\# Autonomous AI Software Engineer

\# System Architecture



\## 1. Architecture Overview



The Autonomous AI Software Engineer follows a modular

client-server architecture.



The frontend communicates with the backend through REST APIs.

The backend coordinates the AI agent, database, GitHub

integration, and isolated test execution environment.



\## 2. Main Components



\### 2.1 Frontend



Technology: React



Responsibilities:

\- User interface

\- GitHub repository selection

\- Coding issue submission

\- Task progress display

\- Code diff review

\- Test result display

\- User approval and rejection



\### 2.2 Backend



Technology: Python and FastAPI



Responsibilities:

\- Handle frontend requests

\- Validate user input

\- Manage application logic

\- Coordinate AI agent operations

\- Communicate with the database

\- Manage GitHub integration

\- Return task results



\### 2.3 AI Agent



Responsibilities:

\- Understand coding issues

\- Analyze repository context

\- Identify relevant files

\- Generate implementation plans

\- Generate code patches

\- Analyze test failures

\- Suggest code corrections



\### 2.4 Database



Technology: PostgreSQL



Stores:

\- User information

\- Connected repositories

\- Coding tasks

\- Task status

\- Implementation plans

\- Code change summaries

\- Test results

\- Pull request information



\### 2.5 GitHub Integration



Responsibilities:

\- Authenticate users securely

\- Retrieve repository information

\- Access repository files

\- Create task branches

\- Commit approved changes

\- Push branches

\- Create pull requests



\### 2.6 Test Runner



Responsibilities:

\- Execute project tests

\- Capture standard output and errors

\- Detect test failures

\- Return test results to the backend

\- Support limited AI correction attempts



Generated code must execute inside an isolated environment

with restricted permissions and resource limits.



\## 3. Request Workflow



1\. User submits a coding issue.

2\. Frontend sends the request to FastAPI.

3\. Backend creates a task in PostgreSQL.

4\. GitHub integration retrieves repository context.

5\. AI agent analyzes the issue.

6\. AI generates an implementation plan.

7\. AI generates a proposed code patch.

8\. User reviews the proposed changes.

9\. Approved changes are applied to a separate branch.

10\. Test runner executes the required tests.

11\. AI analyzes failures and may attempt corrections.

12\. User reviews the final changes.

13\. Backend creates a GitHub pull request.

14\. Task status and results are saved in PostgreSQL.



\## 4. Communication



Frontend to Backend:

REST API over HTTP/HTTPS



Backend to Database:

SQLAlchemy with PostgreSQL



Backend to AI:

LLM API



Backend to GitHub:

GitHub REST API and Git



Backend to Test Runner:

Controlled execution interface



Frontend to Backend for live updates:

WebSocket



\## 5. Security Principles



\- Protect user credentials and access tokens.

\- Use secure authentication.

\- Validate all incoming requests.

\- Never expose API keys in frontend code.

\- Execute generated code in an isolated sandbox.

\- Restrict network access and filesystem access.

\- Require approval before applying code changes.

\- Use separate branches for generated changes.

\- Never automatically merge pull requests.



\## 6. Architecture Goal



The system should be modular, maintainable, testable,

and scalable.



Each component should have a clear responsibility

and communicate through defined interfaces.



