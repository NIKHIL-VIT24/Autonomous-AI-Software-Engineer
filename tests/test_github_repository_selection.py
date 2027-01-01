import os
import sqlite3

from cryptography.fernet import Fernet
import pytest

from backend.auth_store import AuthStore, AuthStoreError


@pytest.fixture
def selection_store(tmp_path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setattr(
            AuthStore, "_secure_path", staticmethod(lambda *_args, **_kwargs: None)
        )
    return AuthStore(tmp_path / "auth.sqlite3", Fernet.generate_key())


def save_selection(store, owner_id, **overrides):
    selection = {
        "repository_id": 9876,
        "repository_name": "sample",
        "full_repository_name": "owner/sample",
        "owner_login": "owner",
        "is_private": True,
        "default_branch": "main",
        "now": 1234567890,
    }
    selection.update(overrides)
    store.save_github_repository_selection(owner_id, **selection)


def test_initialization_creates_owner_scoped_selection_table(selection_store):
    with selection_store._connection() as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "github_repository_selections"),
        ).fetchone()
        columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(github_repository_selections)"
            )
        }

    assert table is not None
    assert columns == {
        "owner_github_user_id",
        "repository_id",
        "repository_name",
        "full_repository_name",
        "owner_login",
        "is_private",
        "default_branch",
        "updated_at",
    }


def test_save_and_retrieve_selection(selection_store):
    save_selection(selection_store, "101")

    assert selection_store.get_github_repository_selection("101") == {
        "repository_id": 9876,
        "repository_name": "sample",
        "full_repository_name": "owner/sample",
        "owner_login": "owner",
        "is_private": True,
        "default_branch": "main",
        "updated_at": 1234567890,
    }


def test_save_replaces_only_the_same_owners_selection(selection_store):
    save_selection(selection_store, "101")
    save_selection(
        selection_store,
        "101",
        repository_id=9877,
        repository_name="replacement",
        full_repository_name="owner/replacement",
        now=1234567891,
    )

    assert selection_store.get_github_repository_selection("101")["repository_id"] == 9877
    assert selection_store.get_github_repository_selection("102") is None


def test_delete_removes_only_the_requested_owners_selection(selection_store):
    save_selection(selection_store, "101")
    save_selection(selection_store, "102", repository_id=2222)

    selection_store.delete_github_repository_selection("101")

    assert selection_store.get_github_repository_selection("101") is None
    assert selection_store.get_github_repository_selection("102")["repository_id"] == 2222


def test_missing_selection_returns_none_and_delete_is_idempotent(selection_store):
    assert selection_store.get_github_repository_selection("101") is None
    selection_store.delete_github_repository_selection("101")
    assert selection_store.get_github_repository_selection("101") is None


def test_two_owners_are_isolated_for_read_replace_and_delete(selection_store):
    save_selection(selection_store, "101", repository_id=1111)
    save_selection(selection_store, "202", repository_id=2222)

    # Saving an owner-scoped value cannot update the other owner's row.
    save_selection(selection_store, "202", repository_id=3333)
    assert selection_store.get_github_repository_selection("101")["repository_id"] == 1111
    assert selection_store.get_github_repository_selection("202")["repository_id"] == 3333

    selection_store.delete_github_repository_selection("101")
    assert selection_store.get_github_repository_selection("101") is None
    assert selection_store.get_github_repository_selection("202")["repository_id"] == 3333


@pytest.mark.parametrize(
    "owner_id", [0, -1, True, "", "abc", "-2", "１２３", "9" * 21]
)
def test_invalid_github_owner_ids_are_rejected(selection_store, owner_id):
    with pytest.raises(AuthStoreError, match="selection data is invalid"):
        selection_store.get_github_repository_selection(owner_id)


@pytest.mark.parametrize(
    "metadata",
    [
        {"repository_id": True},
        {"repository_id": 0},
        {"repository_id": -5},
        {"repository_id": 9_223_372_036_854_775_808},
        {"repository_name": " "},
        {"full_repository_name": ""},
        {"owner_login": " "},
        {"is_private": 1},
        {"default_branch": 5},
        {"now": 0},
        {"now": 9_223_372_036_854_775_808},
    ],
)
def test_invalid_repository_ids_and_metadata_are_rejected(
    selection_store, metadata
):
    with pytest.raises(AuthStoreError, match="selection data is invalid"):
        save_selection(selection_store, "101", **metadata)


@pytest.mark.parametrize(
    ("method_name", "arguments", "safe_message"),
    [
        (
            "save_github_repository_selection",
            (
                "101",
            ),
            "selection could not be saved",
        ),
        (
            "get_github_repository_selection",
            ("101",),
            "selection could not be retrieved",
        ),
        (
            "delete_github_repository_selection",
            ("101",),
            "selection could not be deleted",
        ),
    ],
)
def test_database_failures_are_sanitized(
    selection_store, monkeypatch, method_name, arguments, safe_message
):
    def fail_connect():
        raise sqlite3.OperationalError("sensitive database path and data")

    monkeypatch.setattr(selection_store, "_connect", fail_connect)
    method = getattr(selection_store, method_name)
    with pytest.raises(AuthStoreError) as error:
        if method_name == "save_github_repository_selection":
            method(
                *arguments,
                repository_id=9876,
                repository_name="sample",
                full_repository_name="owner/sample",
                owner_login="owner",
                is_private=True,
                default_branch="main",
                now=1234567890,
            )
        else:
            method(*arguments)

    assert safe_message in str(error.value)
    assert "sensitive database path and data" not in str(error.value)
    assert error.value.__cause__ is None

