"""Encrypted, server-side persistence for GitHub OAuth state and sessions."""

from __future__ import annotations

import hashlib
import csv
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_PATH = BASE_DIR / "backend" / "auth_data" / "auth.sqlite3"


class AuthStoreError(RuntimeError):
    """Raised when authentication data cannot be safely read or written."""


class AuthStore:
    """SQLite store that hashes identifiers and encrypts all OAuth tokens."""

    def __init__(self, database_path: str | Path | None, encryption_key: str | bytes):
        if not encryption_key:
            raise AuthStoreError("The authentication encryption key is not configured.")
        try:
            key_bytes = (
                encryption_key.encode("ascii")
                if isinstance(encryption_key, str)
                else encryption_key
            )
            self._fernet = Fernet(key_bytes)
        except (ValueError, TypeError, UnicodeEncodeError) as error:
            raise AuthStoreError("The authentication encryption key is invalid.") from error

        configured_path = database_path or os.getenv(
            "DEV_PILOT_AUTH_DB_PATH", str(DEFAULT_DATABASE_PATH)
        )
        self.database_path = Path(configured_path).expanduser()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        if self.database_path.is_symlink() or self.database_path.parent.is_symlink():
            raise AuthStoreError("Authentication storage cannot use symbolic links.")
        self._secure_path(self.database_path.parent, directory=True)
        self._initialize()

    @staticmethod
    def _secure_path(path: Path, *, directory: bool) -> None:
        if os.name == "nt":
            icacls = shutil.which("icacls")
            whoami = shutil.which("whoami")
            powershell = shutil.which("powershell") or shutil.which("pwsh")
            if not icacls or not whoami or not powershell:
                raise AuthStoreError("Windows ACLs could not be verified for authentication storage.")
            permissions = "(OI)(CI)F" if directory else "F"
            system_permissions = "(OI)(CI)F" if directory else "F"
            try:
                identity = subprocess.run(
                    [whoami, "/user", "/fo", "csv", "/nh"],
                    capture_output=True, text=True, timeout=10, check=False,
                )
                if identity.returncode != 0:
                    raise AuthStoreError("The active Windows account could not be verified.")
                identity_row = next(csv.reader(io.StringIO(identity.stdout)), [])
                user_sid = identity_row[-1] if identity_row else ""
                if not user_sid.startswith("S-"):
                    raise AuthStoreError("The active Windows account could not be verified.")
                result = subprocess.run(
                    [icacls, str(path), "/inheritance:r", "/grant:r",
                     f"*{user_sid}:{permissions}", f"*S-1-5-18:{system_permissions}",
                     "*S-1-5-32-544:(OI)(CI)F" if directory else "*S-1-5-32-544:F"],
                    capture_output=True, text=True, timeout=10, check=False,
                )
                if result.returncode != 0:
                    raise AuthStoreError("Windows ACLs could not be verified for authentication storage.")
                escaped_path = str(path).replace("'", "''")
                verify_script = (
                    "$acl=Get-Acl -LiteralPath '" + escaped_path + "'; "
                    "$owner=$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value; "
                    "$rules=@($acl.GetAccessRules($true,$true,"
                    "[System.Security.Principal.SecurityIdentifier]) | ForEach-Object { "
                    "[PSCustomObject]@{Sid=$_.IdentityReference.Value; "
                    "Type=$_.AccessControlType.ToString(); Rights=[int]$_.FileSystemRights; "
                    "Inherited=$_.IsInherited; Inheritance=$_.InheritanceFlags.ToString(); "
                    "Propagation=$_.PropagationFlags.ToString()} }); "
                    "ConvertTo-Json -InputObject @{Owner=$owner; Rules=$rules} -Compress -Depth 4"
                )
                verification = subprocess.run(
                    [powershell, "-NoProfile", "-NonInteractive", "-Command", verify_script],
                    capture_output=True, text=True, timeout=10, check=False,
                )
                if verification.returncode != 0:
                    raise AuthStoreError("Windows ACLs could not be verified for authentication storage.")
                try:
                    acl_data = json.loads(verification.stdout)
                    rules = acl_data["Rules"]
                    if isinstance(rules, dict):
                        rules = [rules]
                    expected_sids = {user_sid, "S-1-5-18", "S-1-5-32-544"}
                    expected_inheritance = "ContainerInherit, ObjectInherit" if directory else "None"
                    expected_rights = 2032127  # FileSystemRights.FullControl
                    valid_rules = (
                        isinstance(rules, list)
                        and len(rules) == len(expected_sids)
                        and acl_data["Owner"] in expected_sids
                        and {rule["Sid"] for rule in rules} == expected_sids
                        and all(
                            rule["Type"] == "Allow"
                            and rule["Rights"] == expected_rights
                            and rule["Inherited"] is False
                            and rule["Inheritance"] == expected_inheritance
                            and rule["Propagation"] == "None"
                            for rule in rules
                        )
                    )
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    valid_rules = False
                if not valid_rules:
                    raise AuthStoreError("Unexpected Windows ACL permissions remain on authentication storage.")
            except (OSError, subprocess.SubprocessError) as error:
                raise AuthStoreError("Windows ACLs could not be applied to authentication storage.") from error
            return
        try:
            os.chmod(path, 0o700 if directory else 0o600)
            mode = path.stat().st_mode & 0o777
            expected = 0o700 if directory else 0o600
            if mode != expected:
                raise OSError("permissions did not take effect")
        except OSError as error:
            raise AuthStoreError("Authentication storage permissions could not be secured.") from error

    @staticmethod
    def hash_identifier(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state_hash TEXT PRIMARY KEY,
                    verifier_encrypted BLOB NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_operation_lock (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    lock_until INTEGER NOT NULL DEFAULT 0,
                    owner_token TEXT,
                    fencing_token INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO auth_operation_lock(id, lock_until, owner_token, fencing_token) VALUES (1, 0, NULL, 0);
                CREATE TABLE IF NOT EXISTS auth_login_limits (
                    client_hash TEXT NOT NULL,
                    window_start INTEGER NOT NULL,
                    attempts INTEGER NOT NULL,
                    PRIMARY KEY(client_hash, window_start)
                );
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    session_hash TEXT PRIMARY KEY,
                    csrf_hash TEXT NOT NULL,
                    github_user_id TEXT NOT NULL,
                    github_login TEXT NOT NULL,
                    access_token_encrypted BLOB NOT NULL,
                    refresh_token_encrypted BLOB,
                    access_expires_at INTEGER,
                    refresh_expires_at INTEGER,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    refresh_lock_until INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS auth_sessions_user_id_idx
                    ON auth_sessions(github_user_id);
                CREATE INDEX IF NOT EXISTS auth_sessions_expiry_idx
                    ON auth_sessions(expires_at);
                CREATE INDEX IF NOT EXISTS oauth_states_expiry_idx
                    ON oauth_states(expires_at);
                CREATE TABLE IF NOT EXISTS github_repository_selections (
                    owner_github_user_id TEXT PRIMARY KEY,
                    repository_id INTEGER NOT NULL CHECK (repository_id > 0),
                    repository_name TEXT NOT NULL,
                    full_repository_name TEXT NOT NULL,
                    owner_login TEXT NOT NULL,
                    is_private INTEGER NOT NULL CHECK (is_private IN (0, 1)),
                    default_branch TEXT,
                    updated_at INTEGER NOT NULL CHECK (updated_at > 0)
                );
                CREATE TABLE IF NOT EXISTS github_issue_plans (
                    plan_id TEXT PRIMARY KEY,
                    owner_github_user_id TEXT NOT NULL,
                    repository_id INTEGER NOT NULL CHECK (repository_id > 0),
                    issue_number INTEGER NOT NULL CHECK (issue_number > 0),
                    analyzed_commit_sha TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('Awaiting approval', 'Approved', 'Rejected')),
                    created_at INTEGER NOT NULL CHECK (created_at > 0),
                    updated_at INTEGER NOT NULL CHECK (updated_at > 0)
                );
                CREATE INDEX IF NOT EXISTS github_issue_plans_owner_idx
                    ON github_issue_plans(owner_github_user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS github_code_changes (
                    change_id TEXT PRIMARY KEY,
                    owner_github_user_id TEXT NOT NULL,
                    repository_id INTEGER NOT NULL CHECK (repository_id > 0),
                    issue_number INTEGER NOT NULL CHECK (issue_number > 0),
                    plan_id TEXT NOT NULL,
                    analyzed_commit_sha TEXT NOT NULL,
                    workspace_relative_path TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN (
                        'Awaiting code approval', 'Approved', 'Rejected', 'Applying', 'Applied', 'Failed'
                    )),
                    created_at INTEGER NOT NULL CHECK (created_at > 0),
                    updated_at INTEGER NOT NULL CHECK (updated_at > 0)
                );
                CREATE INDEX IF NOT EXISTS github_code_changes_owner_idx
                    ON github_code_changes(owner_github_user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS github_branch_operations (
                    operation_id TEXT PRIMARY KEY,
                    owner_github_user_id TEXT NOT NULL,
                    repository_id INTEGER NOT NULL CHECK (repository_id > 0),
                    branch_name TEXT NOT NULL,
                    base_branch TEXT NOT NULL,
                    base_commit_sha TEXT,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    created_at INTEGER NOT NULL CHECK (created_at > 0),
                    updated_at INTEGER NOT NULL CHECK (updated_at > 0)
                );
                CREATE INDEX IF NOT EXISTS github_branch_ops_owner_idx
                    ON github_branch_operations(owner_github_user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS github_pr_workflows (
                    workflow_id TEXT PRIMARY KEY,
                    owner_github_user_id TEXT NOT NULL,
                    repository_id INTEGER NOT NULL CHECK (repository_id > 0),
                    change_id TEXT,
                    issue_number INTEGER,
                    branch_name TEXT NOT NULL,
                    base_branch TEXT NOT NULL,
                    commit_sha TEXT,
                    committed_files_json TEXT,
                    commit_message TEXT,
                    pr_number INTEGER,
                    pr_url TEXT,
                    pr_title TEXT,
                    pr_state TEXT,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    created_at INTEGER NOT NULL CHECK (created_at > 0),
                    updated_at INTEGER NOT NULL CHECK (updated_at > 0)
                );
                CREATE INDEX IF NOT EXISTS github_pr_workflows_owner_idx
                    ON github_pr_workflows(owner_github_user_id, updated_at DESC);
                """
            )
            # Non-destructive additive migrations for existing SQLite databases.
            lock_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(auth_operation_lock)").fetchall()
            }
            if "owner_token" not in lock_columns:
                connection.execute("ALTER TABLE auth_operation_lock ADD COLUMN owner_token TEXT")
            if "fencing_token" not in lock_columns:
                connection.execute(
                    "ALTER TABLE auth_operation_lock ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0"
                )
            change_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(github_code_changes)").fetchall()
            }
            if "rollback_status" not in change_columns:
                connection.execute("ALTER TABLE github_code_changes ADD COLUMN rollback_status TEXT")
            if "rollback_error" not in change_columns:
                connection.execute("ALTER TABLE github_code_changes ADD COLUMN rollback_error TEXT")
            if "rolled_back_at" not in change_columns:
                connection.execute("ALTER TABLE github_code_changes ADD COLUMN rolled_back_at INTEGER")
        if self.database_path.exists():
            self._secure_path(self.database_path, directory=False)

    def _encrypt(self, value: str | None) -> bytes | None:
        return self._fernet.encrypt(value.encode("utf-8")) if value else None

    def _decrypt(self, value: bytes | None) -> str | None:
        if value is None:
            return None
        try:
            return self._fernet.decrypt(value).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as error:
            raise AuthStoreError("Stored authentication data could not be decrypted.") from error

    def create_oauth_state(
        self, state: str, verifier: str, *, now: int | None = None, ttl: int = 600
    ) -> None:
        created_at = int(time.time() if now is None else now)
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO oauth_states(state_hash, verifier_encrypted, created_at, expires_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    self.hash_identifier(state),
                    self._encrypt(verifier),
                    created_at,
                    created_at + ttl,
                ),
            )

    def consume_oauth_state(self, state: str, *, now: int | None = None) -> str | None:
        current_time = int(time.time() if now is None else now)
        state_hash = self.hash_identifier(state)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT verifier_encrypted, expires_at FROM oauth_states WHERE state_hash = ?",
                (state_hash,),
            ).fetchone()
            connection.execute("DELETE FROM oauth_states WHERE state_hash = ?", (state_hash,))
            connection.commit()
        if row is None or row["expires_at"] <= current_time:
            return None
        return self._decrypt(row["verifier_encrypted"])

    def create_session(
        self,
        *,
        session_id: str,
        csrf_token: str,
        github_user_id: str,
        github_login: str,
        access_token: str,
        refresh_token: str | None,
        access_expires_at: int | None,
        refresh_expires_at: int | None,
        expires_at: int,
        now: int | None = None,
    ) -> None:
        created_at = int(time.time() if now is None else now)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO auth_sessions(
                    session_hash, csrf_hash, github_user_id, github_login,
                    access_token_encrypted, refresh_token_encrypted,
                    access_expires_at, refresh_expires_at, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.hash_identifier(session_id),
                    self.hash_identifier(csrf_token),
                    str(github_user_id),
                    github_login,
                    self._encrypt(access_token),
                    self._encrypt(refresh_token),
                    access_expires_at,
                    refresh_expires_at,
                    created_at,
                    expires_at,
                ),
            )

    def get_session(
        self, session_id: str, *, now: int | None = None
    ) -> dict[str, Any] | None:
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM auth_sessions WHERE session_hash = ?",
                (self.hash_identifier(session_id),),
            ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= current_time:
            self.delete_session(session_id)
            return None
        return {
            "session_hash": row["session_hash"],
            "csrf_hash": row["csrf_hash"],
            "github_user_id": row["github_user_id"],
            "github_login": row["github_login"],
            "access_token": self._decrypt(row["access_token_encrypted"]),
            "refresh_token": self._decrypt(row["refresh_token_encrypted"]),
            "access_expires_at": row["access_expires_at"],
            "refresh_expires_at": row["refresh_expires_at"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "refresh_lock_until": row["refresh_lock_until"],
        }

    def update_tokens(
        self,
        session_hash: str,
        *,
        access_token: str,
        refresh_token: str | None,
        access_expires_at: int | None,
        refresh_expires_at: int | None,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """UPDATE auth_sessions
                   SET access_token_encrypted = ?, refresh_token_encrypted = ?,
                       access_expires_at = ?, refresh_expires_at = ?, refresh_lock_until = 0
                   WHERE session_hash = ?""",
                (
                    self._encrypt(access_token),
                    self._encrypt(refresh_token),
                    access_expires_at,
                    refresh_expires_at,
                    session_hash,
                ),
            )

    def rotate_csrf(self, session_hash: str, csrf_token: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE auth_sessions SET csrf_hash = ? WHERE session_hash = ?",
                (self.hash_identifier(csrf_token), session_hash),
            )

    def acquire_refresh_lock(
        self, session_hash: str, *, now: int | None = None, lease_seconds: int = 30
    ) -> bool:
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            cursor = connection.execute(
                """UPDATE auth_sessions SET refresh_lock_until = ?
                   WHERE session_hash = ? AND refresh_lock_until <= ?""",
                (current_time + lease_seconds, session_hash, current_time),
            )
            return cursor.rowcount == 1

    def release_refresh_lock(self, session_hash: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE auth_sessions SET refresh_lock_until = 0 WHERE session_hash = ?",
                (session_hash,),
            )

    def acquire_auth_operation(self, *, now: int | None = None, lease_seconds: int = 60) -> str | None:
        current_time = int(time.time() if now is None else now)
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise AuthStoreError("Authentication operation lock lease must be positive.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT lock_until, fencing_token FROM auth_operation_lock WHERE id = 1"
            ).fetchone()
            if row is None or row["lock_until"] > current_time:
                return None
            next_fence = int(row["fencing_token"] or 0) + 1
            owner_token = f"{next_fence}:{secrets.token_hex(16)}"
            cursor = connection.execute(
                "UPDATE auth_operation_lock "
                "SET lock_until = ?, owner_token = ?, fencing_token = ? "
                "WHERE id = 1 AND lock_until <= ?",
                (current_time + lease_seconds, owner_token, next_fence, current_time),
            )
            return owner_token if cursor.rowcount == 1 else None

    def is_auth_operation_owner(self, owner_token: str | None, *, now: int | None = None) -> bool:
        if not isinstance(owner_token, str) or not owner_token:
            return False
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT lock_until, owner_token FROM auth_operation_lock WHERE id = 1"
            ).fetchone()
        return bool(
            row is not None
            and row["owner_token"] == owner_token
            and int(row["lock_until"]) > current_time
        )

    def release_auth_operation(self, owner_token: str | None = None) -> bool:
        if not isinstance(owner_token, str) or not owner_token:
            return False
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE auth_operation_lock "
                "SET lock_until = 0, owner_token = NULL "
                "WHERE id = 1 AND owner_token = ?",
                (owner_token,),
            )
            return cursor.rowcount == 1

    def count_sessions_for_user(self, github_user_id: str, *, now: int | None = None) -> int:
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (current_time,))
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM auth_sessions WHERE github_user_id = ?",
                (str(github_user_id),),
            ).fetchone()
        return int(row["total"])

    def delete_session(self, session_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE session_hash = ?",
                (self.hash_identifier(session_id),),
            )

    @staticmethod
    def _validate_github_user_id(github_user_id: str | int) -> str:
        if isinstance(github_user_id, bool) or not isinstance(github_user_id, (str, int)):
            raise AuthStoreError("GitHub repository selection data is invalid.")
        value = str(github_user_id)
        if (
            not value.isascii()
            or not value.isdigit()
            or len(value) > 20
            or int(value) <= 0
        ):
            raise AuthStoreError("GitHub repository selection data is invalid.")
        return value

    @staticmethod
    def _validate_repository_selection(
        repository_id: int,
        repository_name: str,
        full_repository_name: str,
        owner_login: str,
        is_private: bool,
        default_branch: str | None,
    ) -> None:
        if (
            isinstance(repository_id, bool)
            or not isinstance(repository_id, int)
            or repository_id <= 0
            or repository_id > 9_223_372_036_854_775_807
            or not isinstance(repository_name, str)
            or not repository_name.strip()
            or not isinstance(full_repository_name, str)
            or not full_repository_name.strip()
            or not isinstance(owner_login, str)
            or not owner_login.strip()
            or type(is_private) is not bool
            or (default_branch is not None and not isinstance(default_branch, str))
        ):
            raise AuthStoreError("GitHub repository selection data is invalid.")

    def save_github_repository_selection(
        self,
        github_user_id: str | int,
        *,
        repository_id: int,
        repository_name: str,
        full_repository_name: str,
        owner_login: str,
        is_private: bool,
        default_branch: str | None,
        now: int | None = None,
    ) -> None:
        """Save the single selected repository scoped to its authenticated owner."""
        owner_id = self._validate_github_user_id(github_user_id)
        self._validate_repository_selection(
            repository_id,
            repository_name,
            full_repository_name,
            owner_login,
            is_private,
            default_branch,
        )
        updated_at = int(time.time() if now is None else now)
        if updated_at <= 0 or updated_at > 9_223_372_036_854_775_807:
            raise AuthStoreError("GitHub repository selection data is invalid.")
        try:
            with self._connection() as connection:
                connection.execute(
                    """INSERT INTO github_repository_selections(
                           owner_github_user_id, repository_id, repository_name,
                           full_repository_name, owner_login, is_private,
                           default_branch, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(owner_github_user_id) DO UPDATE SET
                           repository_id = excluded.repository_id,
                           repository_name = excluded.repository_name,
                           full_repository_name = excluded.full_repository_name,
                           owner_login = excluded.owner_login,
                           is_private = excluded.is_private,
                           default_branch = excluded.default_branch,
                           updated_at = excluded.updated_at""",
                    (
                        owner_id,
                        repository_id,
                        repository_name,
                        full_repository_name,
                        owner_login,
                        int(is_private),
                        default_branch,
                        updated_at,
                    ),
                )
        except sqlite3.Error:
            raise AuthStoreError("GitHub repository selection could not be saved.") from None

    def get_github_repository_selection(
        self, github_user_id: str | int
    ) -> dict[str, Any] | None:
        """Retrieve a selection only for the explicitly supplied authenticated owner."""
        owner_id = self._validate_github_user_id(github_user_id)
        try:
            with self._connection() as connection:
                row = connection.execute(
                    """SELECT repository_id, repository_name, full_repository_name,
                              owner_login, is_private, default_branch, updated_at
                       FROM github_repository_selections
                       WHERE owner_github_user_id = ?""",
                    (owner_id,),
                ).fetchone()
        except sqlite3.Error:
            raise AuthStoreError("GitHub repository selection could not be retrieved.") from None
        if row is None:
            return None
        return {
            "repository_id": row["repository_id"],
            "repository_name": row["repository_name"],
            "full_repository_name": row["full_repository_name"],
            "owner_login": row["owner_login"],
            "is_private": bool(row["is_private"]),
            "default_branch": row["default_branch"],
            "updated_at": row["updated_at"],
        }

    def delete_github_repository_selection(self, github_user_id: str | int) -> None:
        """Delete only the selection owned by the explicitly supplied owner."""
        owner_id = self._validate_github_user_id(github_user_id)
        try:
            with self._connection() as connection:
                connection.execute(
                    "DELETE FROM github_repository_selections WHERE owner_github_user_id = ?",
                    (owner_id,),
                )
        except sqlite3.Error:
            raise AuthStoreError("GitHub repository selection could not be deleted.") from None

    @staticmethod
    def _validate_issue_plan(plan_id: str, repository_id: int, issue_number: int,
                             commit_sha: str, plan_json: str, status: str) -> tuple[str, str]:
        if (not isinstance(plan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", plan_id)
                or type(repository_id) is not int or not 1 <= repository_id <= 9_223_372_036_854_775_807
                or type(issue_number) is not int or not 1 <= issue_number <= 2_147_483_647
                or not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit_sha)
                or not isinstance(plan_json, str) or status not in {"Awaiting approval", "Approved", "Rejected"}):
            raise AuthStoreError("GitHub issue plan data is invalid.")
        try:
            if len(plan_json.encode("utf-8")) > 65_536:
                raise AuthStoreError("GitHub issue plan data is invalid.")
        except UnicodeEncodeError:
            raise AuthStoreError("GitHub issue plan data is invalid.") from None
        try:
            plan = json.loads(plan_json)
        except (TypeError, json.JSONDecodeError):
            raise AuthStoreError("GitHub issue plan data is invalid.") from None
        if (not isinstance(plan, dict) or type(plan.get("repository_id")) is not int
                or type(plan.get("issue_number")) is not int
                or plan.get("repository_id") != repository_id or plan.get("issue_number") != issue_number
                or plan.get("analyzed_commit_sha") != commit_sha):
            raise AuthStoreError("GitHub issue plan data is invalid.")
        return plan_id, plan_json

    @staticmethod
    def _issue_plan_row(row: sqlite3.Row) -> dict[str, Any]:
        try:
            plan = json.loads(row["plan_json"])
        except (TypeError, json.JSONDecodeError):
            raise AuthStoreError("GitHub issue plan data is invalid.") from None
        if not isinstance(plan, dict):
            raise AuthStoreError("GitHub issue plan data is invalid.")
        try:
            AuthStore._validate_issue_plan(
                row["plan_id"], row["repository_id"], row["issue_number"],
                row["analyzed_commit_sha"], row["plan_json"], row["status"],
            )
        except AuthStoreError:
            raise AuthStoreError("GitHub issue plan data is invalid.") from None
        return {
            "plan_id": row["plan_id"], "repository_id": row["repository_id"],
            "issue_number": row["issue_number"], "analyzed_commit_sha": row["analyzed_commit_sha"],
            "status": row["status"], "created_at": row["created_at"],
            "updated_at": row["updated_at"], "plan": plan,
        }

    def save_github_issue_plan(self, github_user_id: str | int, *, plan_id: str,
                               repository_id: int, issue_number: int, commit_sha: str,
                               plan_json: str, status: str = "Awaiting approval",
                               now: int | None = None) -> dict[str, Any]:
        owner_id = self._validate_github_user_id(github_user_id)
        if status != "Awaiting approval":
            raise AuthStoreError("GitHub issue plan data is invalid.")
        plan_id, plan_json = self._validate_issue_plan(
            plan_id, repository_id, issue_number, commit_sha, plan_json, status
        )
        current_time = int(time.time() if now is None else now)
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                count = connection.execute(
                    "SELECT COUNT(*) AS total FROM github_issue_plans WHERE owner_github_user_id = ?",
                    (owner_id,),
                ).fetchone()["total"]
                if count >= 100:
                    raise AuthStoreError("The saved issue plan limit has been reached.")
                connection.execute(
                    """INSERT INTO github_issue_plans(
                        plan_id, owner_github_user_id, repository_id, issue_number,
                        analyzed_commit_sha, plan_json, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (plan_id, owner_id, repository_id, issue_number, commit_sha,
                     plan_json, status, current_time, current_time),
                )
                row = connection.execute(
                    "SELECT * FROM github_issue_plans WHERE plan_id = ? AND owner_github_user_id = ?",
                    (plan_id, owner_id),
                ).fetchone()
        except AuthStoreError:
            raise
        except sqlite3.Error:
            raise AuthStoreError("GitHub issue plan could not be saved.") from None
        return self._issue_plan_row(row)

    def list_github_issue_plans(self, github_user_id: str | int, *, limit: int = 10) -> list[dict[str, Any]]:
        owner_id = self._validate_github_user_id(github_user_id)
        if type(limit) is not int or not 1 <= limit <= 10:
            raise AuthStoreError("GitHub issue plan query is invalid.")
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT * FROM github_issue_plans WHERE owner_github_user_id = ? ORDER BY updated_at DESC LIMIT ?",
                    (owner_id, limit),
                ).fetchall()
        except sqlite3.Error:
            raise AuthStoreError("GitHub issue plans could not be retrieved.") from None
        return [self._issue_plan_row(row) for row in rows]

    def get_github_issue_plan(self, github_user_id: str | int, plan_id: str) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        if not isinstance(plan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", plan_id):
            return None
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM github_issue_plans WHERE owner_github_user_id = ? AND plan_id = ?",
                    (owner_id, plan_id),
                ).fetchone()
        except sqlite3.Error:
            raise AuthStoreError("GitHub issue plan could not be retrieved.") from None
        return self._issue_plan_row(row) if row is not None else None

    def update_github_issue_plan_status(self, github_user_id: str | int, plan_id: str,
                                        status: str, *, now: int | None = None) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        if status not in {"Approved", "Rejected"} or not isinstance(plan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", plan_id):
            raise AuthStoreError("GitHub issue plan status is invalid.")
        current_time = int(time.time() if now is None else now)
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM github_issue_plans WHERE owner_github_user_id = ? AND plan_id = ?",
                    (owner_id, plan_id),
                ).fetchone()
                if row is None:
                    return None
                if row["status"] != "Awaiting approval":
                    raise AuthStoreError("GitHub issue plan status cannot be changed.")
                updated_count = connection.execute(
                    "UPDATE github_issue_plans SET status = ?, updated_at = ? WHERE owner_github_user_id = ? AND plan_id = ? AND status = 'Awaiting approval'",
                    (status, current_time, owner_id, plan_id),
                ).rowcount
                if updated_count != 1:
                    raise AuthStoreError("GitHub issue plan status cannot be changed.")
                updated = connection.execute(
                    "SELECT * FROM github_issue_plans WHERE owner_github_user_id = ? AND plan_id = ?",
                    (owner_id, plan_id),
                ).fetchone()
        except AuthStoreError:
            raise
        except sqlite3.Error:
            raise AuthStoreError("GitHub issue plan status could not be updated.") from None
        return self._issue_plan_row(updated)

    @staticmethod
    def _validate_code_change(change_id: str, owner_id: str, repository_id: int,
                              issue_number: int, plan_id: str, commit_sha: str,
                              workspace_relative_path: str) -> None:
        expected_prefix = hashlib.sha256(
            f"{owner_id}:{repository_id}:{plan_id}:{change_id}".encode("ascii")
        ).hexdigest()
        if (not isinstance(change_id, str) or not re.fullmatch(r"[0-9a-f]{32}", change_id)
                or type(repository_id) is not int or not 1 <= repository_id <= 9_223_372_036_854_775_807
                or type(issue_number) is not int or not 1 <= issue_number <= 2_147_483_647
                or not isinstance(plan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", plan_id)
                or not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", commit_sha)
                or workspace_relative_path != expected_prefix):
            raise AuthStoreError("GitHub code change data is invalid.")

    @staticmethod
    def _code_change_row(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        record = {
            "change_id": row["change_id"], "repository_id": row["repository_id"],
            "issue_number": row["issue_number"], "plan_id": row["plan_id"],
            "analyzed_commit_sha": row["analyzed_commit_sha"],
            "workspace_relative_path": row["workspace_relative_path"],
            "status": row["status"], "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "rollback_status": row["rollback_status"] if "rollback_status" in keys else None,
            "rollback_error": row["rollback_error"] if "rollback_error" in keys else None,
            "rolled_back_at": row["rolled_back_at"] if "rolled_back_at" in keys else None,
        }
        if record["status"] not in {"Awaiting code approval", "Approved", "Rejected", "Applying", "Applied", "Failed"}:
            raise AuthStoreError("GitHub code change data is invalid.")
        return record

    def create_github_code_change(self, github_user_id: str | int, *, change_id: str,
                                  repository_id: int, issue_number: int, plan_id: str,
                                  commit_sha: str, workspace_relative_path: str,
                                  now: int | None = None) -> dict[str, Any]:
        owner_id = self._validate_github_user_id(github_user_id)
        self._validate_code_change(change_id, owner_id, repository_id, issue_number,
                                   plan_id, commit_sha, workspace_relative_path)
        current_time = int(time.time() if now is None else now)
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                count = connection.execute(
                    "SELECT COUNT(*) AS total FROM github_code_changes WHERE owner_github_user_id = ?",
                    (owner_id,),
                ).fetchone()["total"]
                if count >= 100:
                    raise AuthStoreError("The saved code change limit has been reached.")
                connection.execute(
                    """INSERT INTO github_code_changes(
                        change_id, owner_github_user_id, repository_id, issue_number,
                        plan_id, analyzed_commit_sha, workspace_relative_path, status,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Awaiting code approval', ?, ?)""",
                    (change_id, owner_id, repository_id, issue_number, plan_id,
                     commit_sha, workspace_relative_path, current_time, current_time),
                )
                row = connection.execute(
                    "SELECT * FROM github_code_changes WHERE owner_github_user_id = ? AND change_id = ?",
                    (owner_id, change_id),
                ).fetchone()
        except AuthStoreError:
            raise
        except sqlite3.Error:
            raise AuthStoreError("GitHub code change could not be saved.") from None
        return self._code_change_row(row)

    def list_github_code_changes(
        self,
        github_user_id: str | int,
        *,
        status: str | None = None,
        repository_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        owner_id = self._validate_github_user_id(github_user_id)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise AuthStoreError("GitHub code change query limit is invalid.")
        if type(offset) is not int or offset < 0:
            raise AuthStoreError("GitHub code change query offset is invalid.")
        clauses = ["owner_github_user_id = ?"]
        params: list[Any] = [owner_id]
        if status is not None:
            valid_statuses = {"Awaiting code approval", "Approved", "Rejected", "Applying", "Applied", "Failed"}
            if status not in valid_statuses:
                raise AuthStoreError("GitHub code change status filter is invalid.")
            clauses.append("status = ?")
            params.append(status)
        if repository_id is not None:
            if type(repository_id) is not int or repository_id <= 0:
                raise AuthStoreError("GitHub code change repository filter is invalid.")
            clauses.append("repository_id = ?")
            params.append(repository_id)
        where_sql = " AND ".join(clauses)
        try:
            with self._connection() as connection:
                total = int(
                    connection.execute(
                        f"SELECT COUNT(*) AS total FROM github_code_changes WHERE {where_sql}",
                        params,
                    ).fetchone()["total"]
                )
                rows = connection.execute(
                    f"SELECT * FROM github_code_changes WHERE {where_sql} "
                    "ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                    [*params, limit, offset],
                ).fetchall()
        except sqlite3.Error:
            raise AuthStoreError("GitHub code changes could not be listed.") from None
        return [self._code_change_row(row) for row in rows], total

    def update_github_code_change_rollback(
        self,
        github_user_id: str | int,
        change_id: str,
        *,
        rollback_status: str,
        rollback_error: str | None = None,
        now: int | None = None,
    ) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        if (
            not isinstance(change_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", change_id)
            or rollback_status not in {"rolling_back", "rolled_back", "rollback_failed"}
        ):
            raise AuthStoreError("GitHub code change rollback status is invalid.")
        current_time = int(time.time() if now is None else now)
        rolled_back_at = current_time if rollback_status == "rolled_back" else None
        try:
            with self._connection() as connection:
                cursor = connection.execute(
                    "UPDATE github_code_changes "
                    "SET rollback_status = ?, rollback_error = ?, rolled_back_at = ?, updated_at = ? "
                    "WHERE owner_github_user_id = ? AND change_id = ?",
                    (rollback_status, rollback_error, rolled_back_at, current_time, owner_id, change_id),
                )
                if cursor.rowcount == 0:
                    return None
                row = connection.execute(
                    "SELECT * FROM github_code_changes WHERE owner_github_user_id = ? AND change_id = ?",
                    (owner_id, change_id),
                ).fetchone()
        except sqlite3.Error:
            raise AuthStoreError("GitHub code change rollback status could not be updated.") from None
        return self._code_change_row(row)

    def save_branch_operation(
        self,
        github_user_id: str | int,
        *,
        operation_id: str,
        repository_id: int,
        branch_name: str,
        base_branch: str,
        base_commit_sha: str | None,
        status: str,
        error_message: str | None = None,
        now: int | None = None,
    ) -> dict[str, Any]:
        owner_id = self._validate_github_user_id(github_user_id)
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO github_branch_operations(
                    operation_id, owner_github_user_id, repository_id,
                    branch_name, base_branch, base_commit_sha, status,
                    error_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    operation_id, owner_id, repository_id,
                    branch_name, base_branch, base_commit_sha, status,
                    error_message, current_time, current_time,
                ),
            )
            row = connection.execute(
                "SELECT * FROM github_branch_operations WHERE operation_id = ? AND owner_github_user_id = ?",
                (operation_id, owner_id),
            ).fetchone()
        return {key: row[key] for key in row.keys() if key != "owner_github_user_id"}

    def list_branch_operations(
        self, github_user_id: str | int, *, repository_id: int | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        owner_id = self._validate_github_user_id(github_user_id)
        clauses = ["owner_github_user_id = ?"]
        params: list[Any] = [owner_id]
        if repository_id is not None:
            clauses.append("repository_id = ?")
            params.append(repository_id)
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM github_branch_operations WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [{key: row[key] for key in row.keys() if key != "owner_github_user_id"} for row in rows]

    def save_pr_workflow(
        self,
        github_user_id: str | int,
        *,
        workflow_id: str,
        repository_id: int,
        change_id: str | None,
        issue_number: int | None,
        branch_name: str,
        base_branch: str,
        commit_sha: str | None = None,
        committed_files: list[str] | None = None,
        commit_message: str | None = None,
        pr_number: int | None = None,
        pr_url: str | None = None,
        pr_title: str | None = None,
        pr_state: str | None = None,
        status: str,
        error_message: str | None = None,
        now: int | None = None,
    ) -> dict[str, Any]:
        owner_id = self._validate_github_user_id(github_user_id)
        current_time = int(time.time() if now is None else now)
        files_json = json.dumps(committed_files or [])
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO github_pr_workflows(
                    workflow_id, owner_github_user_id, repository_id, change_id, issue_number,
                    branch_name, base_branch, commit_sha, committed_files_json, commit_message,
                    pr_number, pr_url, pr_title, pr_state, status, error_message,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    commit_sha = excluded.commit_sha,
                    committed_files_json = excluded.committed_files_json,
                    commit_message = excluded.commit_message,
                    pr_number = excluded.pr_number,
                    pr_url = excluded.pr_url,
                    pr_title = excluded.pr_title,
                    pr_state = excluded.pr_state,
                    status = excluded.status,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at
                WHERE github_pr_workflows.owner_github_user_id = excluded.owner_github_user_id""",
                (
                    workflow_id, owner_id, repository_id, change_id, issue_number,
                    branch_name, base_branch, commit_sha, files_json, commit_message,
                    pr_number, pr_url, pr_title, pr_state, status, error_message,
                    current_time, current_time,
                ),
            )
            row = connection.execute(
                "SELECT * FROM github_pr_workflows WHERE workflow_id = ? AND owner_github_user_id = ?",
                (workflow_id, owner_id),
            ).fetchone()
        return self._pr_workflow_row(row)

    @staticmethod
    def _pr_workflow_row(row: sqlite3.Row) -> dict[str, Any]:
        result = {key: row[key] for key in row.keys() if key not in {"owner_github_user_id", "committed_files_json"}}
        raw_files = row["committed_files_json"]
        try:
            result["committed_files"] = json.loads(raw_files) if raw_files else []
        except (TypeError, json.JSONDecodeError):
            result["committed_files"] = []
        return result

    def list_pr_workflows(
        self, github_user_id: str | int, *, repository_id: int | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        owner_id = self._validate_github_user_id(github_user_id)
        clauses = ["owner_github_user_id = ?"]
        params: list[Any] = [owner_id]
        if repository_id is not None:
            clauses.append("repository_id = ?")
            params.append(repository_id)
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM github_pr_workflows WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [self._pr_workflow_row(row) for row in rows]

    def get_latest_commit_for_change(
        self, github_user_id: str | int, change_id: str
    ) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM github_pr_workflows "
                "WHERE owner_github_user_id = ? AND change_id = ? AND commit_sha IS NOT NULL "
                "ORDER BY updated_at DESC LIMIT 1",
                (owner_id, change_id),
            ).fetchone()
        return self._pr_workflow_row(row) if row is not None else None

    def get_github_code_change(self, github_user_id: str | int, change_id: str) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        if not isinstance(change_id, str) or not re.fullmatch(r"[0-9a-f]{32}", change_id):
            return None
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM github_code_changes WHERE owner_github_user_id = ? AND change_id = ?",
                    (owner_id, change_id),
                ).fetchone()
        except sqlite3.Error:
            raise AuthStoreError("GitHub code change could not be retrieved.") from None
        return self._code_change_row(row) if row is not None else None

    def transition_github_code_change(self, github_user_id: str | int, change_id: str,
                                      action: str, *, now: int | None = None) -> dict[str, Any] | None:
        owner_id = self._validate_github_user_id(github_user_id)
        transitions = {
            "approve": ("Awaiting code approval", "Approved"),
            "reject": ("Awaiting code approval", "Rejected"),
            "begin_apply": ("Approved", "Applying"),
            "applied": ("Applying", "Applied"),
            "failed": ("Applying", "Failed"),
        }
        transition = transitions.get(action)
        if transition is None or not isinstance(change_id, str) or not re.fullmatch(r"[0-9a-f]{32}", change_id):
            raise AuthStoreError("GitHub code change transition is invalid.")
        current_time = int(time.time() if now is None else now)
        before, after = transition
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    "UPDATE github_code_changes SET status = ?, updated_at = ? "
                    "WHERE owner_github_user_id = ? AND change_id = ? AND status = ?",
                    (after, current_time, owner_id, change_id, before),
                )
                if cursor.rowcount == 0:
                    exists = connection.execute(
                        "SELECT 1 FROM github_code_changes WHERE owner_github_user_id = ? AND change_id = ?",
                        (owner_id, change_id),
                    ).fetchone()
                    if exists is None:
                        return None
                    raise AuthStoreError("GitHub code change status cannot be changed.")
                row = connection.execute(
                    "SELECT * FROM github_code_changes WHERE owner_github_user_id = ? AND change_id = ?",
                    (owner_id, change_id),
                ).fetchone()
        except AuthStoreError:
            raise
        except sqlite3.Error:
            raise AuthStoreError("GitHub code change status could not be updated.") from None
        return self._code_change_row(row)

    def cleanup_expired(self, *, now: int | None = None) -> tuple[int, int]:
        current_time = int(time.time() if now is None else now)
        with self._connection() as connection:
            states = connection.execute(
                "DELETE FROM oauth_states WHERE expires_at <= ?", (current_time,)
            ).rowcount
            sessions = connection.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?", (current_time,)
            ).rowcount
        return int(states), int(sessions)

    def record_login_attempt(
        self, client_identifier: str, *, now: int | None = None,
        limit: int = 10, window_seconds: int = 600,
    ) -> bool:
        current_time = int(time.time() if now is None else now)
        window_start = current_time - (current_time % window_seconds)
        client_hash = self.hash_identifier(client_identifier)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM auth_login_limits WHERE window_start < ?",
                (window_start - window_seconds,),
            )
            connection.execute(
                "INSERT INTO auth_login_limits(client_hash, window_start, attempts) VALUES (?, ?, 1) "
                "ON CONFLICT(client_hash, window_start) DO UPDATE SET attempts = attempts + 1",
                (client_hash, window_start),
            )
            row = connection.execute(
                "SELECT attempts FROM auth_login_limits WHERE client_hash = ? AND window_start = ?",
                (client_hash, window_start),
            ).fetchone()
            return int(row["attempts"]) <= limit
