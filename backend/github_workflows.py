"""Owner-scoped GitHub branch, commit/push, and pull request workflows.

Safety invariants:
- Never modify the repository's default branch directly.
- Never overwrite existing branches.
- Never force-push (`force: false` is hardcoded).
- Never commit unapproved or sensitive files or files containing detected secrets.
- Never merge pull requests automatically (no merge endpoint exists).
"""

from __future__ import annotations

import base64
import hashlib
import re
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import github_auth
from .auth_store import AuthStoreError
from .github_analysis import (
    _api_error,
    _verified_repo_api_base,
    _verified_selection,
)
from .github_code_changes import (
    _get_change,
    _safe_workspace_file,
)
from .github_repositories import (
    GitHubAPIClient,
    GitHubAPIError,
    _require_selection_origin_and_csrf,
)
from .issue_analysis import _contains_secret
from .project_store import ensure_safe_directory, is_sensitive_project_path


router = APIRouter(prefix="/auth/github", tags=["GitHub Branch & PR Workflows"])

_BRANCH_NAME_MAX = 100
_INVALID_BRANCH_CHARS = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


async def no_store_github_workflows(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/auth/github/branches", "/auth/github/pull-requests")):
        response.headers["Cache-Control"] = "no-store"
    return response


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CreateBranchRequest(StrictModel):
    branch_name: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)
    base_branch: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)


class CommitPushRequest(StrictModel):
    branch_name: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)
    base_branch: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)
    commit_message: str | None = Field(default=None, max_length=500)
    expected_head_sha: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{40}$")
    approved: bool = False


class CreatePullRequestRequest(StrictModel):
    change_id: str = Field(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
    branch_name: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)
    base_branch: str = Field(min_length=1, max_length=_BRANCH_NAME_MAX)
    title: str | None = Field(default=None, max_length=250)
    body: str | None = Field(default=None, max_length=10_000)
    confirmed: bool = False


def validate_branch_name(name: str) -> str:
    """Strictly validate a Git branch name per git-check-ref-format rules."""
    if not isinstance(name, str):
        raise HTTPException(status_code=422, detail="Branch name must be a string.")
    cleaned = name.strip()
    if (
        not cleaned
        or len(cleaned) > _BRANCH_NAME_MAX
        or _INVALID_BRANCH_CHARS.search(cleaned)
        or cleaned.startswith(("/", ".", "-"))
        or cleaned.endswith(("/", ".", ".lock"))
        or ".." in cleaned
        or "//" in cleaned
        or "@{" in cleaned
        or cleaned == "@"
        or any(part.startswith(".") or part.endswith(".lock") for part in cleaned.split("/"))
    ):
        raise HTTPException(status_code=422, detail="Invalid Git branch name.")
    return cleaned


def _encode_ref(branch_name: str) -> str:
    return "/".join(urllib.parse.quote(part, safe="") for part in branch_name.split("/"))


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _is_sensitive_commit_path(path: str) -> bool:
    rel = Path(path.replace("\\", "/"))
    return (
        rel.is_absolute()
        or ".." in rel.parts
        or is_sensitive_project_path(rel)
        or any(part.startswith(".") or is_sensitive_project_path(Path(part)) for part in rel.parts)
    )


def _default_commit_message(record: dict[str, Any], file_paths: list[str]) -> str:
    issue_num = record.get("issue_number")
    summary_files = ", ".join(file_paths[:3])
    if len(file_paths) > 3:
        summary_files += f" (+{len(file_paths) - 3} more)"
    if issue_num:
        return f"Implement approved changes for issue #{issue_num} ({summary_files})"
    return f"Apply approved DevPilot changes ({summary_files})"


def _default_pr_title(record: dict[str, Any]) -> str:
    issue_num = record.get("issue_number")
    if issue_num:
        return f"DevPilot AI: Fix for issue #{issue_num}"
    return f"DevPilot AI: Approved code changes ({record['change_id'][:8]})"


def _default_pr_body(record: dict[str, Any], committed_files: list[str], commit_sha: str | None) -> str:
    lines = ["## Summary", ""]
    if record.get("issue_number"):
        lines.append(f"Addresses issue #{record['issue_number']}.")
        lines.append("")
    lines.append(f"- **Code Change ID:** `{record['change_id']}`")
    if commit_sha:
        lines.append(f"- **Commit:** `{commit_sha[:12]}`")
    lines.append("")
    lines.append("## Changed Files")
    lines.append("")
    for path in committed_files:
        lines.append(f"- `{path}`")
    lines.append("")
    lines.append("> **Safety note:** Created with explicit user approval. Automated PR merging is disabled.")
    return "\n".join(lines)


@router.get("/branches")
async def list_branches(
    request: Request,
    response: Response,
    per_page: int = Query(default=30, ge=1, le=100),
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    client, metadata = await _verified_selection(request, authenticated)
    repo_base = _verified_repo_api_base(metadata)
    default_branch = metadata.get("default_branch")
    try:
        upstream = await client.get(f"{repo_base}/branches?per_page={per_page}")
    except GitHubAPIError as error:
        raise _api_error(error) from None
    if not isinstance(upstream.data, list):
        raise HTTPException(status_code=502, detail="GitHub returned invalid branch data.")
    branches = []
    for item in upstream.data:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        commit = item.get("commit") if isinstance(item.get("commit"), dict) else {}
        branches.append({
            "name": item["name"],
            "commit_sha": commit.get("sha"),
            "protected": bool(item.get("protected", False)),
            "is_default": item["name"] == default_branch,
        })
    recent_ops = github_auth._store().list_branch_operations(
        authenticated.github_user_id, repository_id=metadata["id"]
    )
    return {
        "repository_id": metadata["id"],
        "default_branch": default_branch,
        "branches": branches,
        "recent_operations": recent_ops,
    }


@router.post("/branches")
async def create_branch(
    payload: CreateBranchRequest,
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    await _require_selection_origin_and_csrf(request, authenticated)
    branch_name = validate_branch_name(payload.branch_name)
    base_branch = validate_branch_name(payload.base_branch)

    client, metadata = await _verified_selection(request, authenticated)
    default_branch = metadata.get("default_branch")
    if branch_name == default_branch:
        raise HTTPException(
            status_code=400,
            detail="Cannot create or overwrite the repository's default branch.",
        )

    repo_base = _verified_repo_api_base(metadata)
    store = github_auth._store()
    operation_id = uuid.uuid4().hex

    # Verify target branch does not already exist (never overwrite).
    try:
        await client.get(f"{repo_base}/git/ref/heads/{_encode_ref(branch_name)}")
        store.save_branch_operation(
            authenticated.github_user_id,
            operation_id=operation_id,
            repository_id=metadata["id"],
            branch_name=branch_name,
            base_branch=base_branch,
            base_commit_sha=None,
            status="conflict",
            error_message="Branch already exists.",
        )
        raise HTTPException(status_code=409, detail=f"Branch '{branch_name}' already exists.")
    except GitHubAPIError as error:
        if error.code != "not_found":
            raise _api_error(error) from None

    # Resolve base branch SHA.
    try:
        base_resp = await client.get(f"{repo_base}/git/ref/heads/{_encode_ref(base_branch)}")
    except GitHubAPIError as error:
        raise _api_error(error) from None
    base_obj = base_resp.data.get("object") if isinstance(base_resp.data, dict) else None
    base_sha = base_obj.get("sha") if isinstance(base_obj, dict) else None
    if not isinstance(base_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", base_sha):
        raise HTTPException(status_code=502, detail="GitHub returned an invalid base branch reference.")

    # Create new branch ref.
    try:
        await client.request_json(
            "POST",
            f"{repo_base}/git/refs",
            {"ref": f"refs/heads/{branch_name}", "sha": base_sha},
        )
    except GitHubAPIError as error:
        store.save_branch_operation(
            authenticated.github_user_id,
            operation_id=operation_id,
            repository_id=metadata["id"],
            branch_name=branch_name,
            base_branch=base_branch,
            base_commit_sha=base_sha,
            status="failed",
            error_message=str(error),
        )
        raise _api_error(error) from None

    record = store.save_branch_operation(
        authenticated.github_user_id,
        operation_id=operation_id,
        repository_id=metadata["id"],
        branch_name=branch_name,
        base_branch=base_branch,
        base_commit_sha=base_sha,
        status="created",
    )
    return record


@router.post("/issue-code-changes/{change_id}/commit-push")
async def commit_and_push_code_changes(
    change_id: str,
    payload: CommitPushRequest,
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    """Commit ONLY explicitly approved workspace files and push (no force-push) to a non-default branch."""
    response.headers["Cache-Control"] = "no-store"
    await _require_selection_origin_and_csrf(request, authenticated)
    if not payload.approved:
        raise HTTPException(
            status_code=400,
            detail="Explicit approval is required before committing and pushing changes.",
        )

    branch_name = validate_branch_name(payload.branch_name)
    base_branch = validate_branch_name(payload.base_branch)

    store = github_auth._store()
    record, directory, manifest = _get_change(store, authenticated.github_user_id, change_id)
    if record["status"] != "Applied":
        raise HTTPException(status_code=409, detail="Only applied code changes can be committed and pushed.")
    if record.get("rollback_status") == "rolled_back":
        raise HTTPException(status_code=409, detail="Rolled-back code changes cannot be committed.")

    client, metadata = await _verified_selection(request, authenticated)
    if metadata["id"] != record["repository_id"]:
        raise HTTPException(status_code=409, detail="Selected repository does not match these code changes.")
    if branch_name == metadata.get("default_branch"):
        raise HTTPException(
            status_code=400,
            detail="Direct commits to the repository's default branch are blocked. Create a development branch first.",
        )

    # Validate allowlisted workspace files strictly against manifest hashes and secret rules.
    workspace = ensure_safe_directory(directory / "workspace", allowed_root=directory)
    files_to_commit: list[dict[str, str]] = []
    for change in manifest.get("changes", []):
        rel_path = change.get("path", "")
        if _is_sensitive_commit_path(rel_path):
            raise HTTPException(
                status_code=422,
                detail=f"Refusing to commit sensitive or unsafe path: {rel_path}",
            )
        target = _safe_workspace_file(workspace, rel_path, must_exist=True)
        raw_bytes = target.read_bytes()
        if _sha256(raw_bytes) != change.get("proposed_sha256"):
            raise HTTPException(
                status_code=409,
                detail=f"Workspace file '{rel_path}' no longer matches the approved hash.",
            )
        try:
            text_content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail=f"Non-UTF8 file cannot be committed: {rel_path}")
        if _contains_secret(text_content):
            raise HTTPException(
                status_code=422,
                detail=f"Potential secret detected in '{rel_path}'; commit blocked.",
            )
        files_to_commit.append({"path": rel_path, "content": text_content})

    if not files_to_commit:
        raise HTTPException(status_code=422, detail="No approved files available to commit.")

    file_paths = [item["path"] for item in files_to_commit]
    commit_message = (payload.commit_message or "").strip() or _default_commit_message(record, file_paths)
    repo_base = _verified_repo_api_base(metadata)
    workflow_id = uuid.uuid4().hex

    try:
        ref_resp = await client.get(f"{repo_base}/git/ref/heads/{_encode_ref(branch_name)}")
        ref_obj = ref_resp.data.get("object") if isinstance(ref_resp.data, dict) else None
        head_sha = ref_obj.get("sha") if isinstance(ref_obj, dict) else None
        if not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", head_sha):
            raise GitHubAPIError("unexpected_response")
        if payload.expected_head_sha and head_sha.casefold() != payload.expected_head_sha.casefold():
            raise HTTPException(
                status_code=409,
                detail="Target branch moved since preview; refresh branch state and retry.",
            )

        commit_resp = await client.get(f"{repo_base}/git/commits/{head_sha}")
        tree_obj = commit_resp.data.get("tree") if isinstance(commit_resp.data, dict) else None
        base_tree_sha = tree_obj.get("sha") if isinstance(tree_obj, dict) else None
        if not isinstance(base_tree_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", base_tree_sha):
            raise GitHubAPIError("unexpected_response")

        tree_entries = []
        for item in files_to_commit:
            blob_resp = await client.request_json(
                "POST",
                f"{repo_base}/git/blobs",
                {
                    "content": base64.b64encode(item["content"].encode("utf-8")).decode("ascii"),
                    "encoding": "base64",
                },
            )
            blob_sha = blob_resp.data.get("sha") if isinstance(blob_resp.data, dict) else None
            if not isinstance(blob_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", blob_sha):
                raise GitHubAPIError("unexpected_response")
            tree_entries.append({
                "path": item["path"],
                "mode": "100644",
                "type": "blob",
                "sha": blob_sha,
            })

        new_tree_resp = await client.request_json(
            "POST",
            f"{repo_base}/git/trees",
            {"base_tree": base_tree_sha, "tree": tree_entries},
        )
        new_tree_sha = new_tree_resp.data.get("sha") if isinstance(new_tree_resp.data, dict) else None
        if not isinstance(new_tree_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", new_tree_sha):
            raise GitHubAPIError("unexpected_response")

        new_commit_resp = await client.request_json(
            "POST",
            f"{repo_base}/git/commits",
            {
                "message": commit_message,
                "tree": new_tree_sha,
                "parents": [head_sha],
            },
        )
        new_commit_sha = new_commit_resp.data.get("sha") if isinstance(new_commit_resp.data, dict) else None
        if not isinstance(new_commit_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", new_commit_sha):
            raise GitHubAPIError("unexpected_response")

        # Hard safety rule: force is explicitly False (no force-push).
        await client.request_json(
            "PATCH",
            f"{repo_base}/git/refs/heads/{_encode_ref(branch_name)}",
            {"sha": new_commit_sha, "force": False},
        )
    except HTTPException:
        raise
    except GitHubAPIError as error:
        store.save_pr_workflow(
            authenticated.github_user_id,
            workflow_id=workflow_id,
            repository_id=metadata["id"],
            change_id=change_id,
            issue_number=record.get("issue_number"),
            branch_name=branch_name,
            base_branch=base_branch,
            committed_files=file_paths,
            commit_message=commit_message,
            status="commit_failed",
            error_message=str(error),
        )
        raise _api_error(error) from None

    return store.save_pr_workflow(
        authenticated.github_user_id,
        workflow_id=workflow_id,
        repository_id=metadata["id"],
        change_id=change_id,
        issue_number=record.get("issue_number"),
        branch_name=branch_name,
        base_branch=base_branch,
        commit_sha=new_commit_sha,
        committed_files=file_paths,
        commit_message=commit_message,
        status="committed_and_pushed",
    )


@router.post("/pull-requests")
async def create_pull_request(
    payload: CreatePullRequestRequest,
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    """Create a GitHub PR after explicit confirmation. Never auto-merges."""
    response.headers["Cache-Control"] = "no-store"
    await _require_selection_origin_and_csrf(request, authenticated)
    if not payload.confirmed:
        raise HTTPException(
            status_code=400,
            detail="Explicit confirmation is required before creating a pull request.",
        )

    branch_name = validate_branch_name(payload.branch_name)
    base_branch = validate_branch_name(payload.base_branch)
    if branch_name == base_branch:
        raise HTTPException(status_code=422, detail="Source and base branches must be different.")

    store = github_auth._store()
    record = store.get_github_code_change(authenticated.github_user_id, payload.change_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code changes were not found.")
    commit_wf = store.get_latest_commit_for_change(authenticated.github_user_id, payload.change_id)
    if commit_wf is None or commit_wf["branch_name"] != branch_name:
        raise HTTPException(
            status_code=409,
            detail="Commit and push the approved code changes to this branch before creating a pull request.",
        )

    client, metadata = await _verified_selection(request, authenticated)
    if metadata["id"] != record["repository_id"]:
        raise HTTPException(status_code=409, detail="Selected repository does not match these code changes.")
    repo_base = _verified_repo_api_base(metadata)
    head_selector = urllib.parse.quote(f"{metadata['owner_login']}:{branch_name}", safe="")
    base_selector = urllib.parse.quote(base_branch, safe="")

    # Detect duplicate open PRs.
    try:
        existing_resp = await client.get(
            f"{repo_base}/pulls?state=open&head={head_selector}&base={base_selector}"
        )
    except GitHubAPIError as error:
        raise _api_error(error) from None
    if isinstance(existing_resp.data, list) and existing_resp.data:
        existing = existing_resp.data[0]
        raise HTTPException(
            status_code=409,
            detail=f"An open pull request (#{existing.get('number')}) already exists for '{branch_name}' -> '{base_branch}'.",
        )

    title = (payload.title or "").strip() or _default_pr_title(record)
    body = (payload.body or "").strip() or _default_pr_body(
        record, commit_wf.get("committed_files", []), commit_wf.get("commit_sha")
    )

    try:
        pr_resp = await client.request_json(
            "POST",
            f"{repo_base}/pulls",
            {
                "title": title,
                "body": body,
                "head": branch_name,
                "base": base_branch,
            },
        )
    except GitHubAPIError as error:
        store.save_pr_workflow(
            authenticated.github_user_id,
            workflow_id=commit_wf["workflow_id"],
            repository_id=metadata["id"],
            change_id=payload.change_id,
            issue_number=record.get("issue_number"),
            branch_name=branch_name,
            base_branch=base_branch,
            commit_sha=commit_wf.get("commit_sha"),
            committed_files=commit_wf.get("committed_files", []),
            commit_message=commit_wf.get("commit_message"),
            status="pr_failed",
            error_message=str(error),
        )
        raise _api_error(error) from None

    pr_data = pr_resp.data if isinstance(pr_resp.data, dict) else {}
    return store.save_pr_workflow(
        authenticated.github_user_id,
        workflow_id=commit_wf["workflow_id"],
        repository_id=metadata["id"],
        change_id=payload.change_id,
        issue_number=record.get("issue_number"),
        branch_name=branch_name,
        base_branch=base_branch,
        commit_sha=commit_wf.get("commit_sha"),
        committed_files=commit_wf.get("committed_files", []),
        commit_message=commit_wf.get("commit_message"),
        pr_number=pr_data.get("number"),
        pr_url=pr_data.get("html_url"),
        pr_title=pr_data.get("title") or title,
        pr_state=pr_data.get("state") or "open",
        status="pr_created",
    )


@router.get("/pull-requests")
async def list_pull_requests(
    response: Response,
    repository_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=20, ge=1, le=50),
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    workflows = github_auth._store().list_pr_workflows(
        authenticated.github_user_id, repository_id=repository_id, limit=limit
    )
    return {"pull_requests": workflows}


@router.get("/pull-requests/{pr_number}")
async def get_pull_request(
    pr_number: int,
    request: Request,
    response: Response,
    authenticated: github_auth.AuthenticatedGitHubSession = Depends(github_auth.require_github_session),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    if pr_number <= 0:
        raise HTTPException(status_code=422, detail="Invalid pull request number.")
    client, metadata = await _verified_selection(request, authenticated)
    repo_base = _verified_repo_api_base(metadata)
    try:
        pr_resp = await client.get(f"{repo_base}/pulls/{pr_number}")
    except GitHubAPIError as error:
        raise _api_error(error) from None
    pr = pr_resp.data if isinstance(pr_resp.data, dict) else {}
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
    return {
        "pr_number": pr.get("number"),
        "title": pr.get("title"),
        "state": pr.get("state"),
        "html_url": pr.get("html_url"),
        "head_branch": head.get("ref"),
        "base_branch": base.get("ref"),
        "mergeable_state": pr.get("mergeable_state"),
        "draft": bool(pr.get("draft", False)),
        "auto_merge_disabled": True,
    }
