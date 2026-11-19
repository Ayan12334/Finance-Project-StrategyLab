from __future__ import annotations

import sqlite3

from tests.helpers import login_account, register_account


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def test_two_sessions_for_one_account_coexist_and_passive_checks_do_not_renew(client, clock, app):
    assert client.get("/api/accounts/session").status_code == 401
    assert client.post("/api/accounts/activity", json={}).status_code == 401
    assert client.post("/api/accounts/logout", json={}).status_code == 401
    register_account(client)
    first_response, first_token = login_account(client)
    second_response, second_token = login_account(client)
    assert first_response.status_code == second_response.status_code == 200
    assert first_token != second_token

    before = client.get("/api/accounts/session", headers=auth_header(first_token)).json["expires_at"]
    clock.advance(60)
    after = client.get("/api/accounts/session", headers=auth_header(first_token)).json["expires_at"]
    assert after == before

    activity = client.post("/api/accounts/activity", headers=auth_header(first_token), json={})
    assert activity.status_code == 200
    assert activity.json["expires_at"] == clock() + 1800
    assert client.get("/api/accounts/session", headers=auth_header(second_token)).status_code == 200


def test_expiry_is_server_enforced_at_the_exact_thirty_minute_boundary(client, clock):
    register_account(client)
    _, token = login_account(client)
    clock.advance(1799.999)
    assert client.get("/api/accounts/session", headers=auth_header(token)).status_code == 200
    clock.advance(0.001)
    assert client.get("/api/accounts/session", headers=auth_header(token)).status_code == 401
    assert client.post("/api/accounts/activity", headers=auth_header(token), json={}).status_code == 401


def test_expired_session_cannot_be_revived_by_late_activity(client, clock):
    register_account(client)
    _, token = login_account(client)
    clock.advance(1800)
    assert client.post("/api/accounts/activity", headers=auth_header(token), json={}).status_code == 401
    clock.advance(-10)
    assert client.get("/api/accounts/session", headers=auth_header(token)).status_code == 401


def test_idle_expiry_is_tab_specific_and_expires_each_account_independently(client, clock):
    register_account(client, "first@example.com")
    register_account(client, "second@example.com")
    _, first_tab_a = login_account(client, "first@example.com")
    _, first_tab_b = login_account(client, "first@example.com")
    _, second_tab = login_account(client, "second@example.com")
    clock.advance(1800)
    for token in (first_tab_a, first_tab_b, second_tab):
        assert client.get("/api/accounts/session", headers=auth_header(token)).status_code == 401


def test_account_logout_revokes_every_same_account_session_but_not_other_account(client):
    register_account(client, "first@example.com")
    register_account(client, "second@example.com")
    _, first_a = login_account(client, "first@example.com")
    _, first_b = login_account(client, "first@example.com")
    _, second = login_account(client, "second@example.com")

    result = client.post("/api/accounts/logout", headers=auth_header(first_a), json={})
    assert result.status_code == 200
    assert client.get("/api/accounts/session", headers=auth_header(first_a)).status_code == 401
    assert client.get("/api/accounts/session", headers=auth_header(first_b)).status_code == 401
    assert client.get("/api/accounts/session", headers=auth_header(second)).status_code == 200


def test_activity_after_timeout_does_not_make_session_valid(client, clock):
    register_account(client)
    _, token = login_account(client)
    clock.advance(1800)
    response = client.post("/api/accounts/activity", headers=auth_header(token), json={})
    assert response.status_code == 401
    with sqlite3.connect(client.application.config["DATABASE_PATH"]) as connection:
        expires_at, revoked_at = connection.execute(
            "SELECT expires_at, revoked_at FROM sessions"
        ).fetchone()
    assert expires_at == 1_800_001_800.0
    assert revoked_at == clock()
