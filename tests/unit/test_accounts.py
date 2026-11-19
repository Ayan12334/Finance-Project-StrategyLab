from __future__ import annotations

import sqlite3

import pytest
from werkzeug.security import check_password_hash
from pathlib import Path

from strategylab.backend.db import init_database
from strategylab.config import Config, REPOSITORY_ROOT
from tests.helpers import login_account, register_account


def test_default_database_resolves_to_ignored_repository_instance():
    repository_root = Path(__file__).resolve().parents[2]
    assert Path(Config.DATABASE_PATH) == repository_root / "instance" / "strategylab.sqlite3"
    assert REPOSITORY_ROOT == repository_root
    assert "/instance/" in (repository_root / ".gitignore").read_text(encoding="utf-8")


def test_registration_stores_only_a_password_hash(client, app):
    response = register_account(client)
    assert response.status_code == 201
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        email, password_hash = connection.execute("SELECT email, password_hash FROM users").fetchone()
    assert email == "student@example.com"
    assert password_hash != "Riv3r!"
    assert check_password_hash(password_hash, "Riv3r!")


def test_duplicate_registration_does_not_replace_credentials(client):
    assert register_account(client).status_code == 201
    duplicate = client.post(
        "/api/accounts/register",
        json={"email": "student@example.com", "password": "Other!", "confirmation": "Other!"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json["error"] == "Email already registered."
    assert login_account(client, password="Riv3r!")[0].status_code == 200
    assert login_account(client, password="Other!")[0].status_code == 401


def test_email_identity_is_case_sensitive(client):
    assert register_account(client, "Student@example.com").status_code == 201
    assert register_account(client, "student@example.com").status_code == 201
    assert login_account(client, "Student@example.com")[0].status_code == 200
    assert login_account(client, "student@example.com")[0].status_code == 200
    assert login_account(client, "STUDENT@example.com")[0].json["error"] == "Email not registered"


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        (" student@example.com", "Remove spaces from the beginning or end of the email."),
        ("student@example.com ", "Remove spaces from the beginning or end of the email."),
        ("student.example.com", "Email must contain @."),
    ],
)
def test_email_validation_rejects_surrounding_spaces_and_missing_at(client, email, expected):
    response = register_account(client, email)
    assert response.status_code == 400
    assert response.json["error"] == expected


def test_password_is_not_trimmed_or_case_normalised(client):
    assert register_account(client, password=" Secret ").status_code == 201
    assert login_account(client, password=" Secret ")[0].status_code == 200
    assert login_account(client, password="Secret")[0].status_code == 401
    assert login_account(client, password=" secret ")[0].status_code == 401


def test_password_mismatch_and_missing_password_are_rejected(client):
    response = client.post(
        "/api/accounts/register",
        json={"email": "student@example.com", "password": "one", "confirmation": "two"},
    )
    assert response.status_code == 400
    assert response.json["error"] == "Passwords don't match. Make sure to enter the same password."
    assert client.post("/api/accounts/login", json={"email": "student@example.com", "password": ""}).status_code == 400


def test_authentication_request_shape_and_size_are_checked(client):
    malformed = client.post("/api/accounts/login", data="{", content_type="application/json")
    assert malformed.status_code == 400
    assert malformed.is_json
    assert client.post("/api/accounts/login", json=["not", "an", "object"]).status_code == 400
    assert client.post("/api/accounts/login", json={"email": None, "password": "x"}).status_code == 400
    assert client.post("/api/accounts/login", json={"email": [], "password": "x"}).status_code == 400
    assert client.post("/api/accounts/login", data=b"x" * (64 * 1024 + 1), content_type="application/json").status_code == 413


@pytest.mark.parametrize("token", ["", "abc", "x" * 43, "é" * 43, "?" * 43])
def test_malformed_bearer_tokens_are_controlled(client, token):
    response = client.get("/api/accounts/session", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.is_json


def test_missing_and_wrong_credentials_have_selected_messages(client):
    assert login_account(client)[0].json["error"] == "Email not registered"
    register_account(client)
    assert login_account(client, password="Wrong")[0].json["error"] == "Incorrect password"


def test_email_and_password_length_bounds_are_rejected_without_truncation(client):
    too_long_email = "a" * 1025 + "@x"
    assert register_account(client, too_long_email).status_code == 400
    too_long_password = "p" * 4097
    result = client.post(
        "/api/accounts/register",
        json={"email": "student@example.com", "password": too_long_password, "confirmation": too_long_password},
    )
    assert result.status_code == 400
    assert "4,096" in result.json["error"]


def test_app_restart_preserves_accounts_and_unsupported_schema_is_unchanged(tmp_path, clock):
    database_path = tmp_path / "persistent.sqlite3"
    config = {"TESTING": True, "DATABASE_PATH": str(database_path), "CLOCK": clock}
    first_app = __import__("strategylab").create_app(config)
    assert register_account(first_app.test_client()).status_code == 201
    __import__("strategylab").create_app(config)
    assert login_account(first_app.test_client())[0].status_code == 200

    incompatible_path = tmp_path / "future.sqlite3"
    with sqlite3.connect(incompatible_path) as connection:
        connection.execute("CREATE TABLE sentinel (value TEXT)")
        connection.execute("INSERT INTO sentinel VALUES ('keep')")
        connection.execute("PRAGMA user_version = 77")
    before = incompatible_path.read_bytes()
    with pytest.raises(RuntimeError, match="unsupported"):
        init_database(incompatible_path)
    assert incompatible_path.read_bytes() == before
